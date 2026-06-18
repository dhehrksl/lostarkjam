"""인게임 캡처 OCR. EasyOCR(한글+영어)로 젬 셀 텍스트를 읽는다.

브라우저 tesseract.js가 작은 한글에 약해, 서버에서 딥러닝 OCR로 처리한다.
리더 초기화(모델 로드)가 무거우므로 최초 1회만 로드해 캐싱한다(스레드 안전).
easyocr/cv2는 지연 임포트라, 미설치 상태여도 서버 기동/다른 API에는 영향이 없다.

정확도 설계(작은 게임 글씨 대응):
- _prep: EasyOCR CRNN은 '밝은 배경·어두운 글자' 학습이라, 어두운 게임 UI는 반전 +
  CLAHE 대비강화 + (작을 때만) 큐빅 업스케일 + 언샤프로 획 경계를 살린다.
- digits 모드: 같은 숫자 crop을 여러 변형으로 읽어 위치별 다수결(TTA). 6↔8·1↔5처럼
  변형마다 실패모드가 다른 오인식을 투표로 안정화하고, '변형 간 일치도'를 신뢰도로 환산.
- text 모드: 옵션이 6종 고정이라 한글 allowlist로 디코딩을 제약해 오인식을 구조적으로 차단.
"""
from __future__ import annotations

import base64
import io
import json
import os
import threading

import numpy as np

_reader = None
_lock = threading.Lock()
_templates = None  # 숫자 템플릿(고정 게임 폰트 글리프). 작은 단일 숫자는 OCR보다 매칭이 정확.

# 옵션 6종(공격력/추가피해/보스피해/아군 피해 강화/아군 공격 강화/낙인력)에 쓰이는
# 한글 글자 + Lv·점·숫자·공백. allowlist에 빠진 글자는 출력 불가하니 누락 주의.
_OPT_ALLOW = "공격력추가피해보스아군강화낙인 Lv.0123456789"


def _get_reader():
    """EasyOCR 리더 싱글톤. 최초 호출 시 모델을 내려받아 로드(느림)."""
    global _reader
    if _reader is None:
        with _lock:
            if _reader is None:
                import easyocr  # 지연 임포트

                # verbose=False: 모델 다운로드 진행바(█)가 Windows cp949 콘솔에서
                # UnicodeEncodeError를 일으키는 문제 회피.
                _reader = easyocr.Reader(["ko", "en"], gpu=False, verbose=False)
    return _reader


def _decode(image: str) -> np.ndarray:
    """data URL("data:image/png;base64,...") 또는 순수 base64 → RGB ndarray."""
    if "," in image:
        image = image.split(",", 1)[1]
    raw = base64.b64decode(image)
    from PIL import Image  # easyocr 설치 시 함께 들어오는 Pillow

    return np.array(Image.open(io.BytesIO(raw)).convert("RGB"))


def _prep(arr: np.ndarray, mode: str) -> np.ndarray:
    """OCR 전처리: 그레이 → (어두우면)반전 → CLAHE → 작을 때만 큐빅 업스케일 → 언샤프."""
    import cv2

    g = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY) if arr.ndim == 3 else arr
    if g.mean() < 110:                      # 어두운 배경(밝은 글자) → 반전
        g = 255 - g
    h, w = g.shape[:2]
    if max(h, w) < 480:                     # 이미 큰 입력은 재확대 금지(삼중확대 방지)
        s = max(2, round(480 / max(h, w)))
        g = cv2.resize(g, (w * s, h * s), interpolation=cv2.INTER_CUBIC)
    g = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8)).apply(g)
    # 숫자는 클라에서 흰색 마스크로 이미 이진화돼 들어오므로 강한 언샤프는 halo만 만든다 → 약하게.
    amt = 0.8 if mode == "digits" else 1.3
    blur = cv2.GaussianBlur(g, (0, 0), 1.0)
    return cv2.addWeighted(g, 1 + amt, blur, -amt, 0)


def _gamma(arr: np.ndarray, gamma: float) -> np.ndarray:
    import cv2

    lut = np.array([((i / 255.0) ** gamma) * 255 for i in range(256)], dtype=np.uint8)
    return cv2.LUT(arr, lut)


def _pack(words: list[dict]) -> dict:
    words = sorted(words, key=lambda w: (round(w["y"] / 10), w["x"]))
    return {
        "text": "\n".join(w["text"] for w in words),
        "lines": [{"text": w["text"]} for w in words],
        "words": words,
    }


def _read_digit_tokens(prepped: np.ndarray) -> list[dict]:
    """전처리된 이미지에서 숫자 토큰을 읽기순(위→아래, 좌→우)으로."""
    reader = _get_reader()
    res = reader.readtext(
        prepped, allowlist="0123456789", detail=1, paragraph=False,
        min_size=5, mag_ratio=1.0, contrast_ths=0.1, adjust_contrast=0.7, add_margin=0.1,
    )
    toks = []
    for bbox, text, conf in res:
        ys = [p[1] for p in bbox]
        xs = [p[0] for p in bbox]
        toks.append({"text": text, "conf": float(conf), "y": float(min(ys)), "x": float(min(xs))})
    toks.sort(key=lambda t: (round(t["y"] / 15), t["x"]))
    return toks


def _get_templates() -> dict:
    """숫자 템플릿(digit_templates.json) 로드·캐시. {값:16x22 float 배열}."""
    global _templates
    if _templates is None:
        path = os.path.join(os.path.dirname(__file__), "digit_templates.json")
        try:
            raw = json.load(open(path, encoding="utf-8"))
            _templates = {int(k): np.array(v, dtype=np.float32) for k, v in raw.items()}
        except Exception:
            _templates = {}
    return _templates


def _normalize_glyph(gray: np.ndarray):
    """digitCrop 출력(어두운 숫자/밝은 배경)에서 숫자 bbox를 16x22 이진으로 정규화."""
    import cv2

    inv = 255 - gray.astype(np.int16)          # 숫자를 밝게
    mx = int(inv.max())
    if mx < 40:
        return None
    bw = (inv > mx * 0.4).astype(np.uint8)
    ys, xs = np.where(bw)
    if len(xs) < 3:
        return None
    bw = bw[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return cv2.resize(bw.astype(np.float32), (16, 22), interpolation=cv2.INTER_AREA)


def _match_digit(gray: np.ndarray):
    """단일 숫자 글리프를 템플릿과 정규화 상관으로 대조. 반환 (값, corr, margin) 또는 None."""
    T = _get_templates()
    if not T:
        return None
    nm = _normalize_glyph(gray)
    if nm is None:
        return None
    a = nm.flatten() - nm.mean()
    na = float(np.linalg.norm(a)) + 1e-6
    scores = {}
    for d, t in T.items():
        b = t.flatten() - t.mean()
        scores[d] = float(a @ b / (na * (float(np.linalg.norm(b)) + 1e-6)))
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    best, corr = ranked[0]
    margin = corr - (ranked[1][1] if len(ranked) > 1 else 0.0)
    return best, corr, margin


def recognize_digits(arr: np.ndarray) -> dict:
    """단일 숫자: ① 고정 폰트 템플릿 매칭 우선(작은 숫자에 OCR보다 정확) → ② 실패 시 TTA OCR 폴백."""
    import cv2

    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY) if arr.ndim == 3 else arr
    # ① 템플릿 매칭 — 상관도/마진이 충분하면 결정적으로 채택
    m = _match_digit(gray)
    if m is not None:
        best, corr, margin = m
        # 진짜 숫자는 corr 0.55~1.0. 비슷한 모양(5↔6)은 margin이 작아도 corr가 높으니
        # margin은 아주 작게만 요구하고 corr로 판정. 템플릿에 없는 1·7은 corr가 낮아 폴백됨.
        if corr >= 0.5:
            conf = min(0.99, 0.45 + corr * 0.35 + min(margin, 0.2) * 1.0)  # margin 작으면(모호) conf↓→노랑
            return _pack([{"text": str(best), "conf": conf, "x": 0.0, "y": 0.0}])

    # ② 폴백: TTA 다수결 OCR (템플릿에 없는 값=1·7 등이나 매칭 애매할 때)
    variants = [arr, _gamma(arr, 0.7)]
    runs = [_read_digit_tokens(_prep(v, "digits")) for v in variants]
    runs = [r for r in runs if r] or runs
    maxlen = max((len(r) for r in runs), default=0)
    words = []
    for i in range(maxlen):
        votes: dict[str, list[float]] = {}
        ys = []
        for r in runs:
            if i < len(r):
                votes.setdefault(r[i]["text"], []).append(r[i]["conf"])
                ys.append(r[i]["y"])
        if not votes:
            continue
        best = max(votes, key=lambda k: (len(votes[k]), sum(votes[k])))
        agree = len(votes[best]) / len(runs)
        conf = agree * (sum(votes[best]) / len(votes[best])) * 0.8  # OCR 폴백은 신뢰도 약간 할인
        words.append({"text": best, "conf": conf, "x": float(i), "y": float(np.mean(ys)) if ys else 0.0})
    return _pack(words)


def recognize_text(arr: np.ndarray) -> dict:
    """옵션 텍스트: 한글 allowlist로 제약해 인식."""
    reader = _get_reader()
    res = reader.readtext(
        _prep(arr, "text"), allowlist=_OPT_ALLOW, detail=1, paragraph=False,
        min_size=8, mag_ratio=1.3, contrast_ths=0.1, adjust_contrast=0.6,
    )
    words = []
    for bbox, text, conf in res:
        ys = [p[1] for p in bbox]
        xs = [p[0] for p in bbox]
        words.append({"text": text, "conf": float(conf), "y": float(min(ys)), "x": float(min(xs))})
    return _pack(words)


def recognize(image: str, mode: str = "text") -> dict:
    """이미지 한 장을 OCR. mode="digits"면 숫자 TTA, 아니면 옵션 텍스트.

    반환: {text, lines:[{text}], words:[{text,conf,x,y}]}.
    capture.html 파서(numberTokens/orderedOptions)와 호환되도록 읽기순 정렬해 준다.
    """
    arr = _decode(image)
    return recognize_digits(arr) if mode == "digits" else recognize_text(arr)
