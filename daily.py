#!/usr/bin/env python3
"""
daily.py - makes ONE satisfying physics-simulation video and sends it to Telegram.

Daily rotation is locked to neon_tower (D PHYSICS).
    python daily.py                 -> neon_tower (fresh recipe, colors, hook, theme every run)
    python daily.py neon_tower      -> force a type (neon_tower / tower_race / circle_burst / press_burst)

Settings (environment variables, or a .env file next to this script):
    GEMINI_API_KEY       optional. Google Gemini (default model: gemini-helium, then gemini-4-hydrogen)
    OPENAI_API_KEY       optional. ChatGPT / OpenAI API (default model: gpt-5.4-mini)
    ANTHROPIC_API_KEY    optional. Claude (default model: claude-haiku-5-5)
    AI_ORDER             optional. Which AI to try first. Default: gemini,openai,anthropic
    GEMINI_MODEL / OPENAI_MODEL / CLAUDE_MODEL   optional. Use another model name
    RECIPE_JSON          optional. A recipe you pasted yourself (from any free chat app)
    TELEGRAM_BOT_TOKEN   where to send the finished video
    TELEGRAM_CHAT_ID     your Telegram chat id
With no AI key at all, a built-in generator creates a non-repeating recipe, color pair, hook, and theme.
Needs FFmpeg installed (ffmpeg + ffprobe on PATH).
"""
import ast
import colorsys
import datetime
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import traceback
import wave

import numpy as np
import requests
from PIL import Image, ImageChops, ImageDraw, ImageFont

try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
except Exception:
    pass

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
W, H = 1080, 1920            # drawing size
OUT_W, OUT_H = 1080, 1920    # video size
FPS = 30
SUB = 8                      # physics sub-steps per frame
SR = 44100                   # audio sample rate
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(BASE_DIR, "output")
HISTORY_FILE = os.path.join(BASE_DIR, "history.json")
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
FFPROBE = os.environ.get("FFPROBE", "ffprobe")

# Plug in new animation modules later as {"my_anim": ("my_module", "MySimClass")}
EXTRA_SIMS = {}
KINDS = ["neon_tower", "tower_race", "circle_burst", "press_burst"] + list(EXTRA_SIMS.keys())
ROTATION = ["neon_tower"]    # daily automatic schedule: ONLY neon_tower

SCALES = {
    "pentatonic": [0, 2, 4, 7, 9],
    "major": [0, 2, 4, 5, 7, 9, 11],
    "minor": [0, 2, 3, 5, 7, 8, 10],
}
THEMES = [
    {"bg": ["#0f0c29", "#302b63"], "palette": ["#ff6b6b", "#feca57", "#48dbfb", "#ff9ff3", "#1dd1a1"], "accent": "#feca57"},
    {"bg": ["#141e30", "#243b55"], "palette": ["#00d2ff", "#3a7bd5", "#f9d423", "#ff4e50", "#c3ff68"], "accent": "#00d2ff"},
    {"bg": ["#1a1a2e", "#16213e"], "palette": ["#e94560", "#f5a623", "#53d8fb", "#a8e6cf", "#ffffff"], "accent": "#e94560"},
    {"bg": ["#200122", "#4a0000"], "palette": ["#ffd700", "#ff8c00", "#ff4500", "#fff5ba", "#ffffff"], "accent": "#ffd700"},
    {"bg": ["#0b3d2e", "#134e4a"], "palette": ["#a3e635", "#facc15", "#22d3ee", "#f472b6", "#fb923c"], "accent": "#a3e635"},
    {"bg": ["#2d1b4e", "#1b1035"], "palette": ["#c084fc", "#f472b6", "#60a5fa", "#34d399", "#fde047"], "accent": "#c084fc"},
]


# ----------------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------------
def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def num(v, default, lo, hi):
    try:
        return clamp(float(v), lo, hi)
    except Exception:
        return default


def valid_hex(s):
    return isinstance(s, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", s.strip()) is not None


def hex2rgb(h):
    h = h.strip().lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb2hex(c):
    return "#%02x%02x%02x" % tuple(int(clamp(v, 0, 255)) for v in c)


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def norm_key(s):
    return re.sub(r"\s+", "", str(s or "").strip().lower())


def is_forbidden_neon_color(rgb):
    """Block yellow/orange/gold hues because gold is strictly reserved for the winner."""
    r_, g_, b_ = [c / 255.0 for c in rgb]
    hue, sat, val = colorsys.rgb_to_hsv(r_, g_, b_)
    return sat > 0.35 and 0.04 <= hue <= 0.20


def note(scale, root, k):
    steps = SCALES[scale]
    octave, i = divmod(int(k), len(steps))
    return root * 2 ** ((12 * octave + steps[i]) / 12.0)


_FONT_PATHS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
]
_font_cache = {}


def font(size):
    size = int(size)
    if size not in _font_cache:
        f = None
        for p in _FONT_PATHS:
            if os.path.exists(p):
                try:
                    f = ImageFont.truetype(p, size)
                    break
                except Exception:
                    pass
        if f is None:
            try:
                f = ImageFont.load_default(size=size)
            except TypeError:
                f = ImageFont.load_default()
        _font_cache[size] = f
    return _font_cache[size]


def fit_font(d, text, max_w, size, min_size=28):
    while size > min_size:
        f = font(size)
        if d.textlength(text, font=f) <= max_w:
            return f
        size -= 4
    return font(min_size)


def label(d, xy, text, size, fill=(255, 255, 255), stroke=4, max_w=None):
    f = fit_font(d, text, max_w, size) if max_w else font(size)
    d.text(xy, text, font=f, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=(0, 0, 0))


def gradient(top, bottom):
    t = np.linspace(0, 1, H)[:, None, None]
    arr = np.array(top)[None, None, :] * (1 - t) + np.array(bottom)[None, None, :] * t
    arr = np.repeat(arr, W, axis=1).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def make_sprite(r, rgb):
    """A shiny ball picture (anti-aliased)."""
    s = int(2 * r + 4)
    k = 4
    big = Image.new("RGBA", (s * k, s * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    c = s * k / 2.0
    R = r * k

    def circ(cx, cy, rad, col):
        d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=col + (255,))

    circ(c, c, R, mix(rgb, (0, 0, 0), 0.35))
    circ(c - 0.04 * R, c - 0.06 * R, 0.88 * R, rgb)
    circ(c - 0.32 * R, c - 0.36 * R, 0.26 * R, mix(rgb, (255, 255, 255), 0.65))
    return big.resize((s, s), Image.LANCZOS), s / 2.0


# ----------------------------------------------------------------------------
# Safe formulas (AI writes them as text; only simple math is allowed)
# ----------------------------------------------------------------------------
_FUNCS = {"min": min, "max": max, "abs": abs, "sqrt": math.sqrt, "log": math.log, "exp": math.exp,
          "sin": math.sin, "cos": math.cos, "floor": math.floor, "ceil": math.ceil, "round": round}


class Formula:
    def __init__(self, text):
        self.text = str(text).strip()
        if not self.text or len(self.text) > 100:
            raise ValueError("formula empty or too long: %r" % self.text)
        try:
            self.tree = ast.parse(self.text.replace("^", "**"), mode="eval").body
        except SyntaxError as e:
            raise ValueError("bad formula %r: %s" % (self.text, e))

    def _ev(self, n, env):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in env:
                return env[n.id]
            if n.id == "pi":
                return math.pi
            raise ValueError("unknown name %r in formula %r" % (n.id, self.text))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = self._ev(n.operand, env)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a = self._ev(n.left, env)
            b = self._ev(n.right, env)
            o = type(n.op)
            if o is ast.Add:
                return a + b
            if o is ast.Sub:
                return a - b
            if o is ast.Mult:
                return a * b
            if o is ast.Div:
                return a / b
            if o is ast.Mod:
                return a % b
            if o is ast.Pow:
                if abs(b) > 80:
                    raise ValueError("exponent too big in %r" % self.text)
                return float(a) ** b
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and not n.keywords:
            return _FUNCS[n.func.id](*[self._ev(a, env) for a in n.args])
        raise ValueError("not allowed in formula %r" % self.text)

    def check(self, samples):
        for env in samples:
            try:
                v = self._ev(self.tree, env)
            except ValueError:
                raise
            except Exception as e:
                raise ValueError("formula %r fails for %s (%s)" % (self.text, env, e))
            if isinstance(v, complex) or not math.isfinite(v):
                raise ValueError("formula %r gives a bad number for %s" % (self.text, env))
        return self

    def __call__(self, **env):
        try:
            v = self._ev(self.tree, env)
            if isinstance(v, complex) or not math.isfinite(v):
                return 0.0
            return float(v)
        except Exception:
            return 0.0


S_HP = [dict(i=i, F=F) for F in (6, 10, 14) for i in (1, 3, F)]
S_HP_NEON = [dict(i=i, F=F) for F in (12, 20) for i in (1, 8, F)]
S_QSTEP = [dict(q=q, k=k) for q in (0.5, 100.0, 1e6, 1e15) for k in (1, 10, 25)]
S_NSTEP = [dict(n=n, k=k) for n in (1, 70, 150, 5000) for k in (1, 10, 25)]
S_SPAWN = [dict(t=t) for t in (0, 5, 20, 50)]
S_DMG = [dict(v=v) for v in (0, 3, 10, 30)]
S_WEIGHT = [dict(n=n) for n in (0, 5, 40, 200)]
S_GROW = [dict(n=n, t=t, f=f) for n in (1, 20, 300) for t in (0, 15) for f in (0, 0.5)]


# ----------------------------------------------------------------------------
# Recipes: huge varied pools + strict repeat avoidance
# ----------------------------------------------------------------------------
FALLBACK_TOWER_HP = [("12*i+8", "10*i+14"), ("3*i**2+10", "25*i"), ("40*log(i+1)", "7*i+12"),
                     ("15*sqrt(i)*3", "9*i+10"), ("2**(i/2)*14", "20*i+4"), ("8*i+15*sin(i)+25", "13*i+6")]
FALLBACK_GROWTH = ["n*0.25+1", "sqrt(n)*2+1", "n*0.15+2", "log(n+2)*4", "1+t*0.4", "n*0.35", "3+sin(t)*2+n*0.1"]
WORDS_A = ["Cosmic", "Neon", "Golden", "Electric", "Sugar", "Turbo", "Hyper", "Crystal", "Lava", "Mega"]
WORDS_B = ["Pop", "Rush", "Storm", "Burst", "Crush", "Meltdown", "Bloom", "Frenzy", "Drop", "Surge"]


# 19 real-math presets across 7 distinct archetypes (all verified for story_check & <2,500 balls)
NEON_PRESETS = [
    # 1. Power multiplier vs power multiplier
    dict(sprint=("×3 Power/Floor", 150, "n", 100.0, "q*3"), come=("×5 Power/Floor", 70, "n", 1.0, "q*5"), hp="1280*4**(i-1)"),
    dict(sprint=("×2 Power/Floor", 120, "n", 50.0, "q*2"), come=("×4 Power/Floor", 60, "n", 1.0, "q*4"), hp="900*3**(i-1)"),
    dict(sprint=("×3 Power/Floor", 160, "n", 200.0, "q*3"), come=("×6 Power/Floor", 50, "n", 1.0, "q*6"), hp="2000*4.5**(i-1)"),
    dict(sprint=("×2 Power/Floor", 140, "n", 80.0, "q*2"), come=("×5 Power/Floor", 40, "n", 1.0, "q*5"), hp="1000*3.5**(i-1)"),
    dict(sprint=("×1.5 Power/Floor", 140, "n", 80.0, "q*1.5"), come=("×3 Power/Floor", 60, "n", 1.0, "q*3"), hp="1000*2.2**(i-1)"),
    dict(sprint=("×4 Power/Floor", 130, "n", 300.0, "q*4"), come=("×7 Power/Floor", 45, "n", 1.0, "q*7"), hp="1500*5.5**(i-1)"),
    dict(sprint=("×2.5 Power/Floor", 110, "n", 120.0, "q*2.5"), come=("×4.5 Power/Floor", 55, "n", 1.0, "q*4.5"), hp="1000*3.4**(i-1)"),
    dict(sprint=("×2 Power/Floor", 220, "n", 150.0, "q*2"), come=("×3.5 Power/Floor", 65, "n", 1.0, "q*3.5"), hp="1000*2.7**(i-1)"),
    # 2. Fixed balls vs multiplying balls
    dict(sprint=("300 Balls (Fixed)", 300, "n", 100.0, "q"), come=("×1.4 Balls/Floor", 2, "n*1.4", 100.0, "q"), hp="1000*1.2**(i-1)"),
    dict(sprint=("250 Balls (Fixed)", 250, "n", 100.0, "q"), come=("×1.35 Balls/Floor", 4, "n*1.35", 100.0, "q"), hp="1000*1.18**(i-1)"),
    dict(sprint=("180 Balls (Fixed)", 180, "n", 100.0, "q"), come=("×1.3 Balls/Floor", 5, "n*1.3", 100.0, "q"), hp="1000*1.16**(i-1)"),
    # 3. Dividing giant power vs multiplying small power
    dict(sprint=("÷2 Power/Floor", 90, "n", 1e9, "q/2"), come=("×3 Power/Floor", 50, "n", 1.0, "q*3"), hp="1000*1.5**(i-1)"),
    dict(sprint=("÷1.5 Power/Floor", 85, "n", 1e9, "q/1.5"), come=("×2.5 Power/Floor", 60, "n", 1.0, "q*2.5"), hp="1000*1.4**(i-1)"),
    # 4. Additive power vs multiplicative power
    dict(sprint=("+10K Power/Floor", 100, "n", 10000.0, "q+10000"), come=("×2.4 Power/Floor", 70, "n", 1.0, "q*2.4"), hp="1000*1.7**(i-1)"),
    dict(sprint=("+1M Power/Floor", 100, "n", 1e6, "q+1000000"), come=("×3.5 Power/Floor", 60, "n", 1.0, "q*3.5"), hp="1000*2.4**(i-1)"),
    # 5. Shrinking balls vs growing balls
    dict(sprint=("-12% Balls/Floor", 400, "n*0.88", 10.0, "q"), come=("+32% Balls/Floor", 6, "n*1.32", 10.0, "q"), hp="1000*1.1**(i-1)"),
    # 6. Constant power vs multiplying power
    dict(sprint=("Constant Power", 180, "n", 10000.0, "q"), come=("×2.2 Power/Floor", 60, "n", 1.0, "q*2.2"), hp="1000*1.5**(i-1)"),
    # 7. Hybrid ball + power growth & ball head-start
    dict(sprint=("×2 Power/Floor", 200, "n", 50.0, "q*2"), come=("×1.25 Balls & ×3 Pwr", 5, "n*1.25", 1.0, "q*3"), hp="1000*2.8**(i-1)"),
    dict(sprint=("600 Balls · ×1.5 Pwr", 600, "n", 100.0, "q*1.5"), come=("15 Balls · ×3 Pwr", 15, "n", 1.0, "q*3"), hp="1000*2.2**(i-1)"),
]

# 16 high-contrast non-gold neon pairs (no yellow/orange/gold hues)
NEON_PAIRS = [
    (("BLUE", "#28afff"), ("CRIMSON", "#ff2d73")),
    (("CYAN", "#00e5ff"), ("MAGENTA", "#ff3df2")),
    (("MINT", "#4dffb8"), ("VIOLET", "#b36bff")),
    (("TEAL", "#19d3c5"), ("PINK", "#ff5fa8")),
    (("EMERALD", "#00e676"), ("SCARLET", "#ff264f")),
    (("ICE", "#4cc9f0"), ("FUCHSIA", "#f72585")),
    (("ACID", "#39ff14"), ("PURPLE", "#9d4edd")),
    (("AQUA", "#22d3ee"), ("RUBY", "#ff1744")),
    (("COBALT", "#3b82f6"), ("SPRING", "#00f5a0")),
    (("LAVENDER", "#a78bfa"), ("CORAL", "#ff3b6b")),
    (("INDIGO", "#6366f1"), ("ROSE", "#fb7185")),
    (("JADE", "#10f0a8"), ("BERRY", "#e83cff")),
    (("SKY", "#38bdf8"), ("RED", "#ff3355")),
    (("CYAN", "#00f5d4"), ("BERRY", "#c74cff")),
    (("BLUE", "#3898ff"), ("PINK", "#ff4d94")),
    (("SPRING", "#2ee68a"), ("MAGENTA", "#ff38b8")),
]

# 8 ultra-dark background gradients (max RGB <= 40 so neon balls pop)
NEON_BGS = [
    ["#04040a", "#0d0f24"],  # Deep Midnight
    ["#06040f", "#170b28"],  # Obsidian Violet
    ["#03090c", "#081e26"],  # Abyss Teal
    ["#0a0408", "#200914"],  # Crimson Night
    ["#030a07", "#0a2118"],  # Emerald Shadow
    ["#050712", "#111b36"],  # Cosmic Navy
    ["#09040d", "#1c0e24"],  # Dark Plum
    ["#04060d", "#101720"],  # Storm Slate
]

NEON_BG_STYLES = ["clean", "stars", "grid"]

NEON_HOOKS = [
    ("99% GUESS WRONG!", "WAIT FOR FLOOR %d!", "%s or %s? Comment first!"),
    ("ONLY 1% GET IT RIGHT!", "WATCH THE FINAL FLOOR!", "%s or %s? Guess now!"),
    ("THIS ENDS BY INCHES!", "WHO BREAKS FLOOR %d FIRST?", "%s or %s? Comment your pick!"),
    ("IMPOSSIBLE COMEBACK?!", "DON'T TRUST THE EARLY LEAD!", "%s or %s? Lock your vote!"),
    ("PURE MATH, ZERO LUCK!", "CAN IT BEAT FLOOR %d?", "Team %s or Team %s?"),
    ("PLOT TWIST AT THE END!", "WAIT FOR THE LAST 5 SECONDS!", "%s vs %s — who wins?"),
    ("EXPONENTIAL SHOCK!", "ONE TOWER IS ABOUT TO SNAP!", "%s or %s? Pick before 5s!"),
    ("PHOTO FINISH ALERT!", "FLOOR %d CHANGES EVERYTHING!", "%s or %s? Drop your answer!"),
    ("SLOW START, HUGE END?", "WATCH HOW FAST IT FLIPS!", "%s or %s? Comment below!"),
    ("MATH NEVER LIES!", "WHO SURVIVES TO FLOOR %d?", "%s vs %s — make your call!"),
    ("FAST START TRAP!", "WAIT UNTIL FLOOR 15!", "%s or %s? Who takes #1?"),
    ("DEAD HEAT RACE!", "LESS THAN 10% APART!", "%s or %s? Guess the winner!"),
    ("NO FAKE TIMERS!", "REAL PHYSICS TO FLOOR %d!", "Pick %s or %s right now!"),
    ("UNDERDOG STORY?!", "WATCH THE COMEBACK RUN!", "%s vs %s — comment early!"),
    ("BLINK AND MISS IT!", "THE ENDING IS INSANE!", "%s or %s? Who breaks first?"),
]


def neon_rule_sig(rc):
    parts = [
        norm_key(rc["left"]["balls_step"].text) + "|" + norm_key(rc["left"]["power_step"].text),
        norm_key(rc["right"]["balls_step"].text) + "|" + norm_key(rc["right"]["power_step"].text),
    ]
    return "||".join(sorted(parts))


def _short_rule(rule_text):
    return rule_text.split("/")[0].replace("(Fixed)", "").strip()


def _recent_neon(history, n=16):
    return [h for h in history if h.get("kind") == "neon_tower"][-n:]


def _neon_pair_key(c1, c2):
    return frozenset([str(c1).strip().lower(), str(c2).strip().lower()])


def is_duplicate_neon(rc, history):
    recent = _recent_neon(history, 16)
    title_k = norm_key(rc["title"])
    sig_k = neon_rule_sig(rc)
    pair_k = _neon_pair_key(rgb2hex(rc["left"]["color"]), rgb2hex(rc["right"]["color"]))
    hook_k = norm_key(rc["hook"]["main"])

    for h in recent:
        if norm_key(h.get("title")) == title_k:
            return "title %r was already used recently" % rc["title"]
        if h.get("rule_sig") and h.get("rule_sig") == sig_k:
            return "the same power/ball formula pair was already used recently"
    for h in recent[-6:]:
        if h.get("left_color") and h.get("right_color"):
            if _neon_pair_key(h.get("left_color"), h.get("right_color")) == pair_k:
                return "color pair %s / %s was already used recently" % (
                    rgb2hex(rc["left"]["color"]), rgb2hex(rc["right"]["color"])
                )
        if h.get("hook_main") and norm_key(h.get("hook_main")) == hook_k:
            return "hook %r was already used recently" % rc["hook"]["main"]
    return None


def neon_fallback(rng, history=None):
    history = history or []
    recent = _recent_neon(history, 16)
    used_titles = {norm_key(h.get("title")) for h in recent}
    used_sigs = {h.get("rule_sig") for h in recent if h.get("rule_sig")}
    used_pairs = {
        _neon_pair_key(h.get("left_color"), h.get("right_color"))
        for h in recent[-10:] if h.get("left_color") and h.get("right_color")
    }
    used_hooks = {norm_key(h.get("hook_main")) for h in recent[-10:] if h.get("hook_main")}
    used_bgs = {tuple(c.lower() for c in h.get("bg", [])) for h in recent[-4:] if isinstance(h.get("bg"), list)}

    def preset_sig(p):
        sp, co = p["sprint"], p["come"]
        parts = [norm_key(sp[2]) + "|" + norm_key(sp[4]), norm_key(co[2]) + "|" + norm_key(co[4])]
        return "||".join(sorted(parts))

    fresh_presets = []
    for p in NEON_PRESETS:
        t1 = norm_key("%s vs %s" % (_short_rule(p["sprint"][0]), _short_rule(p["come"][0])))
        t2 = norm_key("%s vs %s" % (_short_rule(p["come"][0]), _short_rule(p["sprint"][0])))
        if preset_sig(p) not in used_sigs and t1 not in used_titles and t2 not in used_titles:
            fresh_presets.append(p)
    p = rng.choice(fresh_presets or NEON_PRESETS)

    fresh_pairs = [pr for pr in NEON_PAIRS if _neon_pair_key(pr[0][1], pr[1][1]) not in used_pairs]
    (ln, lc), (rn, rc_) = rng.choice(fresh_pairs or NEON_PAIRS)
    if rng.random() < 0.5:
        (ln, lc), (rn, rc_) = (rn, rc_), (ln, lc)

    fresh_bgs = [bg for bg in NEON_BGS if tuple(bg) not in used_bgs]
    bg = rng.choice(fresh_bgs or NEON_BGS)
    bg_style = rng.choice(NEON_BG_STYLES)

    floors = 20
    come_left = rng.random() < 0.5
    sp, co = p["sprint"], p["come"]
    mk = lambda name, col, r: {
        "name": name, "color": col, "rule": r[0], "balls0": r[1],
        "balls_step": r[2], "power0": r[3], "power_step": r[4],
    }
    left, right = (mk(ln, lc, co), mk(rn, rc_, sp)) if come_left else (mk(ln, lc, sp), mk(rn, rc_, co))

    fresh_hooks = [
        hk for hk in NEON_HOOKS
        if norm_key(hk[1] % floors if "%d" in hk[1] else hk[1]) not in used_hooks
    ]
    badge, main, sub = rng.choice(fresh_hooks or NEON_HOOKS)
    title = "%s vs %s" % (_short_rule(left["rule"]), _short_rule(right["rule"]))
    return {
        "title": title[:60],
        "caption": "Which tower breaks all %d floors first? 100%% real math!" % floors,
        "hashtags": ["#satisfying", "#asmr", "#physics", "#math", "#shorts", "#dphysics"],
        "bg": bg,
        "bg_style": bg_style,
        "hook": {"badge": badge, "main": main % floors if "%d" in main else main, "sub": sub % (ln, rn)},
        "floors": floors,
        "hp": p["hp"],
        "seconds": rng.choice([50, 51, 52, 53, 54, 55]),
        "margin": round(rng.uniform(5.5, 9.5), 1),
        "winner": "left" if come_left else "right",
        "left": left,
        "right": right,
    }


def fallback_recipe(kind, rng, history=None):
    if kind == "neon_tower":
        return neon_fallback(rng, history)
    th = rng.choice(THEMES)
    name = "%s %s" % (rng.choice(WORDS_A), rng.choice(WORDS_B))
    common = {"caption": "Watch the math play out!", "hashtags": ["#satisfying", "#asmr", "#oddlysatisfying", "#simulation", "#fyp", "#shorts"],
              "bg": th["bg"], "palette": th["palette"], "accent": th["accent"],
              "scale": rng.choice(list(SCALES)), "root_hz": rng.choice([220, 262, 294, 330]),
              "ball_radius": rng.choice([13, 14, 15, 16]), "bounce": round(rng.uniform(0.4, 0.75), 2),
              "gravity": rng.choice([1200, 1500, 1800])}
    if kind == "tower_race":
        a, b = rng.choice(FALLBACK_TOWER_HP)
        common.update({"title": "Tower Race: " + name, "floors": rng.choice([8, 10, 12]),
                       "left": {"name": "RED", "color": "#ff5252", "hp": a, "spawn": "8+t*0.15"},
                       "right": {"name": "BLUE", "color": "#448aff", "hp": b, "spawn": "8+sin(t)*2+t*0.15"},
                       "damage": "v*0.8", "weight": "0.12*n"})
    else:
        title = ("Circle: " if kind == "circle_burst" else "Hydraulic Press: ") + name
        common.update({"title": title, "growth": rng.choice(FALLBACK_GROWTH), "tick": rng.choice([0.4, 0.5, 0.6]),
                       "start_balls": 3, "fill_target": 0.55})
    return common


def _fix_power_step(raw_text, default):
    s = str(raw_text or default).strip()
    # Guard against older history entries that wrote variable `p` instead of `q`
    if re.search(r"\bp\b", s) and not re.search(r"\bq\b", s):
        s = re.sub(r"\bp\b", "q", s)
    return s


def clean_recipe(kind, raw, rng):
    """Turn whatever the AI sent into a safe, complete recipe. Raises ValueError for bad formulas."""
    raw = raw if isinstance(raw, dict) else {}
    th = rng.choice(THEMES)
    bg = raw.get("bg")
    if not (isinstance(bg, list) and len(bg) == 2 and all(valid_hex(c) for c in bg)):
        bg = th["bg"]
    pal = raw.get("palette")
    if not (isinstance(pal, list) and 3 <= len(pal) <= 8 and all(valid_hex(c) for c in pal)):
        pal = th["palette"]
    accent = raw.get("accent") if valid_hex(raw.get("accent")) else th["accent"]
    tags = raw.get("hashtags")
    if not isinstance(tags, list):
        tags = ["#satisfying", "#asmr", "#shorts"]
    tags = [("#" + str(t).lstrip("#").replace(" ", ""))[:30] for t in tags if str(t).strip()][:8]
    scale = raw.get("scale") if raw.get("scale") in SCALES else rng.choice(list(SCALES))
    rc = {
        "kind": kind,
        "title": str(raw.get("title") or "Satisfying Simulation").strip()[:60],
        "caption": str(raw.get("caption") or "Watch the math play out!").strip()[:200],
        "hashtags": tags,
        "bg": [hex2rgb(c) for c in bg],
        "palette": [hex2rgb(c) for c in pal],
        "accent": hex2rgb(accent),
        "scale": scale,
        "root": num(raw.get("root_hz"), 262.0, 130, 523),
        "bounce": num(raw.get("bounce"), 0.55, 0.2, 0.85),
        "gravity": num(raw.get("gravity"), 1500, 600, 2400),
        "tscale": 1.0,
    }
    if kind == "neon_tower":
        # Enforce ultra-dark backgrounds so neon glow stays crisp
        raw_bg = raw.get("bg")
        if isinstance(raw_bg, list) and len(raw_bg) == 2 and all(valid_hex(c) for c in raw_bg):
            rgb_bg = [hex2rgb(c) for c in raw_bg]
            if all(max(c) <= 45 for c in rgb_bg):
                rc["bg"] = rgb_bg
            else:
                rc["bg"] = [hex2rgb(c) for c in rng.choice(NEON_BGS)]
        else:
            rc["bg"] = [hex2rgb(c) for c in rng.choice(NEON_BGS)]
        rc["grid"] = mix(rc["bg"][1], (160, 175, 220), 0.22)
        bg_style = str(raw.get("bg_style") or "").lower().strip()
        rc["bg_style"] = bg_style if bg_style in NEON_BG_STYLES else rng.choice(NEON_BG_STYLES)

        rc["floors"] = int(num(raw.get("floors"), 20, 12, 20))
        rc["seconds"] = num(raw.get("seconds"), 53, 48, 56)
        rc["margin"] = num(raw.get("margin"), 7.5, 5.0, 10.0)
        rc["winner"] = raw.get("winner") if raw.get("winner") in ("left", "right") else rng.choice(["left", "right"])
        rc["hp"] = Formula(raw.get("hp") or "1280*4**(i-1)").check(S_HP_NEON)
        h = raw.get("hook") if isinstance(raw.get("hook"), dict) else {}
        rc["hook"] = {"badge": str(h.get("badge") or "99% GUESS WRONG!").upper()[:28],
                      "main": str(h.get("main") or "WAIT FOR THE FINAL FLOOR!").upper()[:34],
                      "sub": str(h.get("sub") or "Comment your pick first!")[:44]}
        defaults = {"left": ("BLUE", "#28afff", "×3 Power/Floor", 150, 100.0, "q*3"),
                    "right": ("CRIMSON", "#ff2d73", "×5 Power/Floor", 70, 1.0, "q*5")}
        for side, (dn, dc, dr, db, dq, ds) in defaults.items():
            s_ = raw.get(side) if isinstance(raw.get(side), dict) else {}
            col = s_.get("color") if valid_hex(s_.get("color")) else dc
            if is_forbidden_neon_color(hex2rgb(col)):
                raise ValueError("tower color %s is yellow/orange/gold. Gold is only for the winner. Use blue, cyan, "
                                 "magenta, pink, green, mint, red, or violet." % col)
            n0 = int(num(s_.get("balls0"), db, 1, 2500))
            rc[side] = {
                "name": str(s_.get("name") or dn).strip().upper()[:9],
                "color": hex2rgb(col),
                "rule": str(s_.get("rule") or dr).strip()[:34],
                "balls0": n0,
                "balls_step": Formula(s_.get("balls_step") or "n").check(S_NSTEP),
                "power0": num(s_.get("power0"), dq, 0.05, 1e15),
                "power_step": Formula(_fix_power_step(s_.get("power_step"), ds)).check(S_QSTEP),
            }
            n = float(n0)
            for k in range(1, rc["floors"]):
                n = rc[side]["balls_step"](n=n, k=k)
                if n > 2500.5:
                    raise ValueError("the %s tower would have more than 2,500 balls (floor %d). Keep ball counts under 2,500." % (side, k + 1))
        if rc["left"]["color"] == rc["right"]["color"]:
            raise ValueError("the two towers need different colors")
        rc["target"] = rc["seconds"]
        rc["max_seconds"] = 80.0
    elif kind == "tower_race":
        rc["radius"] = num(raw.get("ball_radius"), 15, 12, 17)
        rc["floors"] = int(num(raw.get("floors"), 10, 6, 14))
        rc["damage"] = Formula(raw.get("damage") or "v*0.8").check(S_DMG)
        rc["weight"] = Formula(raw.get("weight") or "0.12*n").check(S_WEIGHT)
        for side, dcol, dname, dhp in (("left", pal[0], "RED", "12*i+8"), ("right", pal[1], "BLUE", "10*i+14")):
            s = raw.get(side) if isinstance(raw.get(side), dict) else {}
            col = s.get("color") if valid_hex(s.get("color")) else dcol
            rc[side] = {
                "name": str(s.get("name") or dname).strip().upper()[:10],
                "color": hex2rgb(col),
                "hp": Formula(s.get("hp") or dhp).check(S_HP),
                "spawn": Formula(s.get("spawn") or "8+t*0.15").check(S_SPAWN),
            }
        rc["target"] = 32.0
        rc["max_seconds"] = 55.0
    else:
        rc["radius"] = num(raw.get("ball_radius"), 15, 13, 20)
        rc["growth"] = Formula(raw.get("growth") or "n*0.25+1").check(S_GROW)
        rc["tick"] = num(raw.get("tick"), 0.5, 0.2, 1.2)
        rc["start_balls"] = int(num(raw.get("start_balls"), 3, 1, 8))
        rc["fill_target"] = num(raw.get("fill_target"), 0.55, 0.4, 0.62)
        rc["press_time"] = 26.0
        rc["target"] = 26.0
        rc["max_seconds"] = 44.0
    return rc


def history_lines(history, kind=None, n=20):
    items = [h for h in history if (kind is None or h.get("kind") == kind)][-n:]
    out = []
    for h in items:
        extra = ""
        if h.get("left_color") and h.get("right_color"):
            extra += " | colors=%s/%s" % (h.get("left_color"), h.get("right_color"))
        if h.get("hook_main"):
            extra += " | hook=%s" % h.get("hook_main")
        out.append("%s | %s | %s | %s%s" % (h.get("date"), h.get("kind"), h.get("title"), h.get("formulas"), extra))
    return "\n".join(out) or "(none yet)"


def build_prompt(kind, history, last_error=None):
    """The text we send to the AI."""
    common = (
        'Return ONE JSON object only (no markdown). Keys: "title" (max 45 chars, catchy, about the math), "caption" (one fun sentence), '
        '"hashtags" (up to 6, include #satisfying #asmr), "scale" ("pentatonic"|"major"|"minor"), "root_hz" (200-440), '
        '"bg" (2 dark hex colors, top to bottom), "palette" (5 bright hex colors), "bounce" (0.3-0.8), "gravity" (900-2000), "ball_radius".\n'
        "Formulas are plain math text using only the listed variables, numbers, + - * / ** and sqrt log exp sin cos min max abs floor ceil round pi.\n"
    )
    if kind == "neon_tower":
        task = (
            "Design today's COMPLETELY NEW recipe for my 100% real-math 'D PHYSICS' two-tower race (20 floors). Balls bounce inside the active floor. Every floor has HP and breaks ONLY when "
            "floor_hp -= hits * per_ball_power reaches 0. Time to break a floor = HP / (balls * power per ball * 1.5 hits per second per ball). No fake timers.\n"
            "BLUEPRINT RULES: (1) One tower is the SPRINTER: fast start, every floor slower than the last, because its effective growth per floor is SMALLER than the HP growth. "
            "(2) The other tower is the COMEBACK: starts weak (often with fewer balls), every floor faster than the last, because its effective growth per floor is BIGGER than the HP growth. "
            "The HP growth per floor must sit BETWEEN the two growth numbers (example: HP x4 per floor between x3 and x5). (3) Photo finish: the winner breaks floor 20 and the loser "
            "still has 5-10% HP left on floor 20. (4) Any 10-year-old must understand both rules in 2 seconds.\n"
            "VARIETY MANDATE: Pick a DIFFERENT rule archetype, DIFFERENT neon color pair, DIFFERENT dark background tint, and DIFFERENT hook headline than the recent history below! "
            "Rule ideas: power multiplier vs power multiplier (x2 vs x4, x4 vs x7, x1.5 vs x3); fixed balls vs multiplying balls (stay under 2500 balls, start >=2 balls); "
            "dividing giant power vs multiplying small power (e.g. 1e9 /2 vs 1 x3); additive power (+10K/floor) vs multiplicative; constant power vs multiplying power; "
            "shrinking balls (-12%) vs growing balls (+32%); hybrid ball+power growth vs pure power.\n"
            'IMPORTANT: In "power_step", ALWAYS use variable q (NOT p) and k. In "balls_step", use variable n and k.\n'
            'Extra keys: "floors" (use 20), "seconds" (50-56), "winner" ("left" or "right"; vary it), "margin" (5-10), '
            '"bg" (2 VERY DARK hex colors, every RGB channel under 40, e.g. ["#050712","#111b36"]), "bg_style" ("clean"|"stars"|"grid"), '
            '"title" (like "×3 Power vs ×5 Power"), '
            '"hp" (formula for floor i; variables i from 1, F=20; keep floor 20 under 1e21), '
            '"hook" = {"badge" (max 24 chars), "main" (max 26 chars), "sub" (max 40 chars)}, '
            '"left" and "right" = {"name" (a color name, max 8 letters), "color" (bright neon hex; NEVER gold, yellow, or orange), '
            '"rule" (short text like "×3 Power/Floor"), "balls0" (start balls), "balls_step" (formula using n, k; "n" = fixed), '
            '"power0" (start power per ball), "power_step" (formula using q, k)}.\n'
            "Ignore palette, ball_radius, bounce, and gravity for this video.\n"
        )
    elif kind == "tower_race":
        task = (
            "Design today's recipe for a satisfying ASMR physics video: two towers race. Balls rain onto each tower. Every floor has hit points; "
            "at 0 HP it breaks and the balls fall to the next floor. The tower whose BOTTOM floor breaks first wins. Use a NEW mathematical idea. Make it a close race.\n"
            'Extra keys: "floors" (8-14 integer), "left" and "right" = {"name" (max 8 chars), "color" (hex), "hp", "spawn"}, "damage", "weight", "ball_radius" (12-17).\n'
            "hp: floor strength, variables i (floor number, 1=top) and F (floor count), typical 10-300. "
            "spawn: balls per second, variable t (seconds), typical 4-20. "
            "damage: HP lost per ball impact, variable v (impact speed, typically 3-20). "
            "weight: HP lost per second from the pile resting on a floor, variable n (balls in the pile), typical result 0-30.\n"
        )
    else:
        what = ("a big circle" if kind == "circle_burst" else "a hydraulic press chamber whose piston slowly crushes down")
        task = (
            "Design today's recipe for a satisfying ASMR physics video: balls multiply inside %s until it is full and BURSTS. "
            "Use a NEW mathematical growth idea.\n"
            'Extra keys: "growth", "tick" (seconds between multiplications, 0.3-0.9), "start_balls" (1-5), "fill_target" (0.45-0.6), "ball_radius" (13-18).\n'
            "growth: how many balls are ADDED each tick; variables n (balls now), t (seconds), f (fill 0-1); typical result 1-40." % what
        )
    prompt = common + task + "\nDo NOT repeat any of these recent titles, formulas, colors, or hooks:\n" + history_lines(history, kind=kind)
    if last_error:
        prompt += "\n\nYour previous answer failed with: %s\nFix it." % last_error
    return prompt


SYSTEM_TEXT = "You design fresh, non-repeating recipes for satisfying physics-simulation videos. Reply with one JSON object only."


def json_from(text):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON found in the AI answer")
    return json.loads(m.group(0))


def _call_gemini(prompt):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        return None
    models = [m.strip() for m in (os.environ.get("GEMINI_MODEL") or "gemini-helium,gemini-4-hydrogen").split(",") if m.strip()]
    last = None
    for gm in models:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % gm,
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
                json={"contents": [{"role": "user", "parts": [{"text": SYSTEM_TEXT + "\n\n" + prompt}]}],
                      "generationConfig": {"responseMimeType": "application/json"}},
                timeout=120)
            r.raise_for_status()
            parts = r.json()["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts if not p.get("thought"))
        except Exception as e:
            last = e
            print("Gemini model %s failed: %s" % (gm, e))
    raise RuntimeError("all Gemini models failed: %s" % last)


def _call_openai(prompt):
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        return None
    model = os.environ.get("OPENAI_MODEL") or "gpt-5.4-mini"
    r = requests.post(
        "https://api.openai.com/v1/chat/completions",
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        json={"model": model,
              "messages": [{"role": "system", "content": SYSTEM_TEXT}, {"role": "user", "content": prompt}],
              "response_format": {"type": "json_object"}},
        timeout=120)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def _call_anthropic(prompt):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    model = os.environ.get("CLAUDE_MODEL") or "claude-haiku-5-5"
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
        json={"model": model, "max_tokens": 1200, "system": SYSTEM_TEXT,
              "messages": [{"role": "user", "content": prompt}]},
        timeout=120)
    r.raise_for_status()
    return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")


PROVIDERS = {"gemini": _call_gemini, "openai": _call_openai, "anthropic": _call_anthropic}


def ask_ai(kind, history, last_error):
    order = (os.environ.get("AI_ORDER") or "gemini,openai,anthropic").lower().replace("claude", "anthropic").replace("chatgpt", "openai")
    prompt = build_prompt(kind, history, last_error)
    for name in [x.strip() for x in order.split(",") if x.strip()]:
        fn = PROVIDERS.get(name)
        if not fn:
            continue
        try:
            text = fn(prompt)
            if text is None:
                continue
            recipe = json_from(text)
            print("Recipe made by: %s" % name)
            return recipe
        except Exception as e:
            print("AI '%s' failed (%s)" % (name, e))
    print("No AI recipe - using the built-in non-repeating generator.")
    return None


# ----------------------------------------------------------------------------
# Physics: Verlet circles, vectorised with numpy (kept for manual runs)
# ----------------------------------------------------------------------------
class Balls:
    def __init__(self, r, cap):
        self.r = float(r)
        self.cap = cap
        self.n = 0
        self.pos = np.zeros((cap, 2))
        self.prev = np.zeros((cap, 2))
        self.col = np.zeros(cap, dtype=int)
        self.grp = np.zeros(cap, dtype=int)
        self.birth = np.zeros(cap)
        self.I = np.zeros(0, dtype=int)
        self.J = np.zeros(0, dtype=int)
        self._tri = np.tri(cap, cap, -1, dtype=bool)

    def add(self, x, y, vx, vy, col, grp=0, birth=0.0):
        if self.n >= self.cap:
            return False
        i = self.n
        dt = 1.0 / (FPS * SUB)
        self.pos[i] = (x, y)
        self.prev[i] = (x - vx * dt, y - vy * dt)
        self.col[i] = col
        self.grp[i] = grp
        self.birth[i] = birth
        self.n += 1
        return True

    def max_step(self):
        n = self.n
        if n == 0:
            return 0.0
        v = self.pos[:n] - self.prev[:n]
        return float(np.hypot(v[:, 0], v[:, 1]).max())

    def integrate(self, g, dt):
        n = self.n
        if n == 0:
            return
        p, q = self.pos[:n], self.prev[:n]
        v = (p - q) * 0.9993
        sp = np.hypot(v[:, 0], v[:, 1])
        k = np.minimum(1.0, 0.9 * self.r / np.maximum(sp, 1e-9))
        v *= k[:, None]
        q[:] = p
        p += v
        p[:, 1] += g * dt * dt

    def build_pairs(self, margin):
        n = self.n
        if n < 2:
            self.I = self.J = np.zeros(0, dtype=int)
            return
        x, y = self.pos[:n, 0], self.pos[:n, 1]
        dx = x[:, None] - x[None, :]
        dy = y[:, None] - y[None, :]
        m = (dx * dx + dy * dy) < (2 * self.r + margin) ** 2
        m &= self._tri[:n, :n]
        self.I, self.J = np.nonzero(m)

    def solve_pairs(self, stiff=0.7):
        I, J = self.I, self.J
        if I.size == 0:
            return
        p = self.pos
        d = p[I] - p[J]
        dist = np.hypot(d[:, 0], d[:, 1])
        ov = 2 * self.r - dist
        m = ov > 0
        if not m.any():
            return
        I, J, d, dist, ov = I[m], J[m], d[m], dist[m], ov[m]
        dist = np.maximum(dist, 1e-6)
        c = d / dist[:, None] * (0.5 * stiff * ov)[:, None]
        n = self.n
        p[:n, 0] += np.bincount(I, c[:, 0], n) - np.bincount(J, c[:, 0], n)
        p[:n, 1] += np.bincount(I, c[:, 1], n) - np.bincount(J, c[:, 1], n)

    def circle(self, c, R, e):
        n = self.n
        p, q = self.pos[:n], self.prev[:n]
        dx, dy = p[:, 0] - c[0], p[:, 1] - c[1]
        d = np.hypot(dx, dy)
        m = d > R - self.r
        if not m.any():
            return
        nx, ny = dx[m] / d[m], dy[m] / d[m]
        px, py = c[0] + nx * (R - self.r), c[1] + ny * (R - self.r)
        vx, vy = p[m, 0] - q[m, 0], p[m, 1] - q[m, 1]
        k = (1 + e) * np.maximum(vx * nx + vy * ny, 0)
        p[m, 0], p[m, 1] = px, py
        q[m, 0], q[m, 1] = px - (vx - k * nx), py - (vy - k * ny)

    def _bound(self, ax, lo, hi, e, vtop=0.0):
        n = self.n
        p, q = self.pos[:n], self.prev[:n]
        c = p[:, ax]
        v = c - q[:, ax]
        m = c < lo
        if m.any():
            rel = v[m] - vtop
            v2 = np.where(rel < 0, vtop - e * rel, v[m])
            p[m, ax] = lo
            q[m, ax] = lo - v2
        c = p[:, ax]
        v = c - q[:, ax]
        m = c > hi
        if m.any():
            v2 = np.where(v[m] > 0, -e * v[m], v[m])
            p[m, ax] = hi
            q[m, ax] = hi - v2

    def box(self, x0, x1, y0, y1, e, vtop=0.0):
        r = self.r
        self._bound(0, x0 + r, x1 - r, e)
        n = self.n
        p, q = self.pos[:n], self.prev[:n]
        c = p[:, 1]
        v = c - q[:, 1]
        m = c < y0 + r
        if m.any():
            rel = v[m] - vtop
            v2 = np.where(rel < 0, vtop - 0.15 * rel, v[m])
            p[m, 1] = y0 + r
            q[m, 1] = y0 + r - v2
        c = p[:, 1]
        v = c - q[:, 1]
        m = c > y1 - r
        if m.any():
            v2 = np.where(v[m] > 0, -e * v[m], v[m])
            p[m, 1] = y1 - r
            q[m, 1] = y1 - r - v2


# ----------------------------------------------------------------------------
# Sound & video writer
# ----------------------------------------------------------------------------
class Audio:
    def __init__(self, seed=1):
        self.ev = []
        self.rng = np.random.default_rng(seed)

    def add(self, t, kind, freq=440.0, vol=0.5):
        self.ev.append((t, kind, freq, vol))

    def _tone(self, f, dur, decay, harm=0.3):
        t = np.arange(int(dur * SR)) / SR
        return (np.sin(2 * np.pi * f * t) + harm * np.sin(4 * np.pi * f * t)) * np.exp(-t * decay)

    def _noise(self, dur, decay, smooth):
        n = int(dur * SR)
        x = self.rng.standard_normal(n)
        if smooth > 1:
            x = np.convolve(x, np.ones(smooth) / smooth, "same")
            x /= max(np.abs(x).max(), 1e-9)
        t = np.arange(n) / SR
        return x * np.exp(-t * decay)

    def render(self, duration):
        buf = np.zeros(int((duration + 1.5) * SR))
        for t, kind, f, vol in self.ev:
            if kind == "pop":
                s = self._tone(f, 0.25, 14)
            elif kind == "tick":
                s = self._tone(f, 0.09, 55, 0.2)
            elif kind == "crunch":
                s = self._noise(0.4, 11, 5) + 0.6 * self._tone(85, 0.4, 16)
            else:
                s = self._tone(48, 1.6, 2.6, 0.5) + 0.8 * self._noise(1.6, 3.5, 14)
            a = int(t * SR)
            if a < 0 or a >= len(buf):
                continue
            s = s[: len(buf) - a] * vol
            buf[a:a + len(s)] += s
        buf = np.tanh(buf * 1.1)
        peak = np.abs(buf).max()
        if peak > 0:
            buf *= 0.9 / peak
        return buf

    def save(self, path, duration):
        data = (self.render(duration) * 32767).astype(np.int16)
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(data.tobytes())


class Writer:
    def __init__(self, path, size=None, fps=None, crf=22, maxrate=None):
        self.size = size or (OUT_W, OUT_H)
        cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % self.size,
               "-r", str(fps or FPS), "-i", "-", "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf)]
        if maxrate:
            cmd += ["-maxrate", maxrate, "-bufsize", "%dM" % (2 * int(maxrate.rstrip("M")))]
        cmd += ["-pix_fmt", "yuv420p", "-movflags", "+faststart", path]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    def write(self, img):
        if img.size != self.size:
            img = img.resize(self.size, Image.BILINEAR)
        self.proc.stdin.write(img.tobytes())

    def write_raw(self, data):
        self.proc.stdin.write(data)

    def close(self):
        self.proc.stdin.close()
        if self.proc.wait() != 0:
            raise RuntimeError("ffmpeg failed while encoding the video")


# ----------------------------------------------------------------------------
# Legacy manual sims (circle_burst, press_burst, tower_race)
# ----------------------------------------------------------------------------
class BurstSim:
    def __init__(self, rc, draw, writer=None, audio=None):
        self.rc, self.draw, self.writer, self.audio = rc, draw, writer, audio
        self.rng = random.Random(rc["seed"])
        self.nrng = np.random.default_rng(rc["seed"])
        self.press = rc["kind"] == "press_burst"
        self.r = rc["radius"]
        self.ft = rc["fill_target"]
        if self.press:
            self.left, self.right, self.floor = 250, 830, 1420
            self.y0, self.y1 = 470, 900
            area = (self.right - self.left) * (self.floor - self.y0)
        else:
            self.C = (W / 2.0, 860.0)
            self.R = 420.0
            area = math.pi * self.R ** 2
        self.cap = int(min(900, self.ft * area / (math.pi * self.r ** 2) * 1.1 + 6))
        self.burst = False
        self.t_burst = None
        self.f_burst = 0.0
        if draw:
            self.sprites = [make_sprite(self.r, c) for c in rc["palette"]]
            self.bg = gradient(*rc["bg"])
            self.base = self._make_base()

    def piston_y(self, t):
        pt = max(self.rc["press_time"] * self.rc["tscale"], 1.0)
        return self.y0 + (self.y1 - self.y0) * min(1.0, t / pt)

    def fill(self, t):
        n = self.b.n
        if self.press:
            h = self.floor - self.piston_y(t)
            return n * math.pi * self.r ** 2 / ((self.right - self.left) * h)
        return n * (self.r / self.R) ** 2

    def inside(self, x, y, m, t):
        if self.press:
            return self.left + m < x < self.right - m and self.piston_y(t) + m < y < self.floor - m
        return math.hypot(x - self.C[0], y - self.C[1]) < self.R - m

    def spawn(self, t):
        b, r = self.b, self.r
        pos = None
        for _ in range(14):
            j = self.rng.randrange(b.n)
            a = self.rng.uniform(0, 2 * math.pi)
            x = b.pos[j, 0] + math.cos(a) * 2.1 * r
            y = b.pos[j, 1] + math.sin(a) * 2.1 * r
            if not self.inside(x, y, r * 1.05, t):
                continue
            d2 = ((b.pos[:b.n, 0] - x) ** 2 + (b.pos[:b.n, 1] - y) ** 2).min()
            if d2 >= (1.9 * r) ** 2:
                pos = (x, y)
                break
        if pos is None:
            if self.press:
                pos = (self.rng.uniform(self.left + 2 * r, self.right - 2 * r), self.piston_y(t) + 2 * r)
            else:
                pos = (self.C[0] + self.rng.uniform(-0.3, 0.3) * self.R, self.C[1] - 0.7 * self.R)
        b.add(pos[0], pos[1], self.rng.uniform(-60, 60), 0, self.rng.randrange(len(self.rc["palette"])), 0, t)

    def walls(self, ts):
        b, e = self.b, self.rc["bounce"]
        if self.burst:
            b.box(0, W, -1e6, 1700, 0.55)
        elif self.press:
            pt = max(self.rc["press_time"] * self.rc["tscale"], 1.0)
            vp = (self.y1 - self.y0) / pt / (FPS * SUB) if ts < pt else 0.0
            b.box(self.left, self.right, self.piston_y(ts), self.floor, e, vp)
        else:
            b.circle(self.C, self.R, e)

    def do_burst(self, t, f):
        b = self.b
        self.burst, self.t_burst, self.f_burst = True, t, f
        n = b.n
        p = b.pos[:n]
        if self.press:
            v = np.stack([self.nrng.uniform(-800, 800, n), self.nrng.uniform(-1500, -200, n)], 1)
        else:
            d = p - np.array(self.C)
            dist = np.maximum(np.hypot(d[:, 0], d[:, 1]), 1.0)
            v = d / dist[:, None] * self.nrng.uniform(500, 1300, n)[:, None]
        b.prev[:n] = p - v / (FPS * SUB)
        if self.audio:
            self.audio.add(t, "boom", 0, 1.0)

    def run(self):
        rc = self.rc
        r = self.r
        self.b = b = Balls(r, self.cap)
        dt = 1.0 / (FPS * SUB)
        tick = max(rc["tick"] * rc["tscale"], 0.08)
        k0 = rc["start_balls"]
        for i in range(k0):
            x = (W / 2.0 if not self.press else (self.left + self.right) / 2.0) + (i - (k0 - 1) / 2.0) * 2.2 * r
            y = (self.C[1] - 0.4 * self.R) if not self.press else self.floor - r - 2
            b.add(x, y, 0, 0, i % len(rc["palette"]), 0, 0)
        next_tick = 0.25
        frame = 0
        while True:
            t = frame / float(FPS)
            f = self.fill(t) if not self.burst else self.f_burst
            if not self.burst:
                while t >= next_tick and b.n < self.cap:
                    k = int(clamp(round(rc["growth"](n=b.n, t=t, f=f)), 1, 80))
                    k = min(k, self.cap - b.n)
                    for _ in range(k):
                        self.spawn(t)
                    if self.audio:
                        idx = 2 + int(clamp(f / self.ft, 0, 1) * 14)
                        self.audio.add(t, "pop", note(rc["scale"], rc["root"], idx), 0.55)
                        for i in range(min(k, 6)):
                            self.audio.add(t + 0.03 * (i + 1), "tick", note(rc["scale"], rc["root"], idx + 2 + i) * 2, 0.16)
                    next_tick += tick
                    f = self.fill(t)
                if f >= self.ft or t >= rc["max_seconds"]:
                    self.do_burst(t, f)
            margin = 2 * b.max_step() * SUB + r
            b.build_pairs(margin)
            for s in range(SUB):
                ts = t + (s + 1) / float(FPS * SUB)
                b.integrate(rc["gravity"], dt)
                for _ in range(2):
                    b.solve_pairs()
                    self.walls(ts)
            if self.draw:
                self.writer.write(self.render(t, f))
            frame += 1
            if self.burst and t >= self.t_burst + 3.6:
                break
            if frame > FPS * 120:
                raise RuntimeError("simulation did not finish")
        return {"duration": self.t_burst, "total": t, "ended": True}

    def _make_base(self):
        rc = self.rc
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        inner = mix(rc["bg"][0], (0, 0, 0), 0.4)
        acc = rc["accent"]
        if self.press:
            cx = W // 2
            d.rounded_rectangle([cx - 170, 330, cx + 170, 410], radius=14, fill=(95, 100, 118))
            d.rectangle([self.left, 410, self.right, self.floor], fill=inner)
            d.rectangle([self.left - 16, 410, self.left, self.floor + 16], fill=acc)
            d.rectangle([self.right, 410, self.right + 16, self.floor + 16], fill=acc)
            d.rectangle([self.left - 16, self.floor, self.right + 16, self.floor + 16], fill=acc)
        else:
            cx, cy = self.C
            R = self.R
            d.ellipse([cx - R - 14, cy - R - 14, cx + R + 14, cy + R + 14], fill=acc)
            d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=inner)
        return img

    def render(self, t, f):
        rc, b = self.rc, self.b
        img = self.bg.copy() if self.burst else self.base.copy()
        d = ImageDraw.Draw(img)
        if self.press and not self.burst:
            yp = self.piston_y(t)
            d.rectangle([W // 2 - 40, 410, W // 2 + 40, yp - 14], fill=(170, 175, 192))
            d.rectangle([self.left, yp - 14, self.right, yp], fill=rc["accent"])
        n = b.n
        off = self.sprites[0][1]
        xs = (b.pos[:n, 0] - off).astype(int).tolist()
        ys = (b.pos[:n, 1] - off).astype(int).tolist()
        for x, y, c in zip(xs, ys, b.col[:n].tolist()):
            sp = self.sprites[c][0]
            img.paste(sp, (x, y), sp)
        label(d, (W / 2, 120), rc["title"], 74, max_w=W - 90)
        label(d, (W / 2, 215), "%d BALLS" % n, 80, fill=rc["accent"])
        bw = 700
        d.rounded_rectangle([W / 2 - bw / 2, 275, W / 2 + bw / 2, 305], radius=15, fill=(30, 30, 40))
        frac = clamp(f / self.ft, 0, 1)
        if frac > 0.02:
            d.rounded_rectangle([W / 2 - bw / 2, 275, W / 2 - bw / 2 + bw * frac, 305], radius=15, fill=rc["accent"])
        label(d, (W / 2, 1345 if not self.press else 1500), "+ " + rc["growth"].text + " balls / tick", 40, stroke=3, max_w=W - 120)
        if self.burst:
            dt_b = t - self.t_burst
            if dt_b < 0.7:
                rad = 60 + dt_b * 1500
                cx, cy = (self.C if not self.press else (W / 2, 900))
                w = max(2, int(40 * (1 - dt_b / 0.7)))
                d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=(255, 255, 255), width=w)
            if dt_b < 0.25:
                img = Image.blend(img, Image.new("RGB", (W, H), (255, 255, 255)), 0.7 * (1 - dt_b / 0.25))
            if dt_b < 0.6:
                a = int(28 * (1 - dt_b / 0.6))
                img = ImageChops.offset(img, self.rng.randint(-a, a), self.rng.randint(-a, a))
            if dt_b < 2.5:
                label(ImageDraw.Draw(img), (W / 2, 640), "BOOM!", 190, fill=rc["accent"], stroke=8)
        return img


class TowerSim:
    def __init__(self, rc, draw, writer=None, audio=None):
        self.rc, self.draw, self.writer, self.audio = rc, draw, writer, audio
        self.rng = random.Random(rc["seed"])
        self.sides = ("left", "right")
        self.F = F = rc["floors"]
        self.x0, self.x1 = [70, 610], [470, 1010]
        self.ytop, self.ybot, self.ground = 450, 1400, 1500
        gap = (self.ybot - self.ytop) / float(F)
        self.yfs = np.array([self.ytop + gap * (i + 1) for i in range(F)])
        self.hp0 = np.zeros((2, F))
        for g, s in enumerate(self.sides):
            for i in range(F):
                self.hp0[g, i] = clamp(rc[s]["hp"](i=i + 1, F=F) * rc["tscale"], 3, 8000)
        self.hp = self.hp0.copy()
        self.active = np.ones((2, F), dtype=bool)
        grid = np.linspace(0, 40, 161)
        self.dgrid = grid
        self.dtab = np.array([clamp(rc["damage"](v=v), 0, 500) for v in grid])
        self.debris = []
        if draw:
            self.bg = gradient(*rc["bg"])
            self.sprites = []
            for s in self.sides:
                c = rc[s]["color"]
                for col in (mix(c, (255, 255, 255), 0.3), c, mix(c, (0, 0, 0), 0.25)):
                    self.sprites.append(make_sprite(rc["radius"], col))

    def floors(self, dt, e):
        b = self.b
        n, r = b.n, b.r
        if n == 0:
            return []
        p, q = b.pos[:n], b.prev[:n]
        y = p[:, 1]
        k = np.searchsorted(self.yfs, y + r, side="right") - 1
        kk = np.clip(k, 0, None)
        yf = self.yfs[kk]
        grp = b.grp[:n]
        ok = (k >= 0) & (yf > y - 30) & self.active[grp, kk] & (y + r > yf)
        if not ok.any():
            return []
        vy = p[ok, 1] - q[ok, 1]
        newy = yf[ok] - r
        vy2 = np.where(vy > 0, -e * vy, vy)
        spd = np.maximum(vy, 0) / dt
        gg, kf = grp[ok], kk[ok]
        p[ok, 1] = newy
        q[ok, 1] = newy - vy2
        sel = spd > 150
        return list(zip(gg[sel].tolist(), kf[sel].tolist(), spd[sel].tolist()))

    def loads(self):
        b, F = self.b, self.F
        n = b.n
        load = np.zeros((2, F))
        if n == 0:
            return load
        y = b.pos[:n, 1]
        j = np.searchsorted(self.yfs, y, side="left")
        for g in (0, 1):
            nxt = np.full(F + 1, F)
            for i in range(F - 1, -1, -1):
                nxt[i] = i if self.active[g, i] else nxt[i + 1]
            kk = nxt[np.clip(j, 0, F)]
            m = (b.grp[:n] == g) & (kk < F)
            if m.any():
                load[g] = np.bincount(kk[m], minlength=F + 1)[:F]
        return load

    def run(self):
        rc, F = self.rc, self.F
        r = rc["radius"]
        self.b = b = Balls(r, 900)
        dt = 1.0 / (FPS * SUB)
        e = rc["bounce"]
        acc = [0.0, 0.0]
        cnt = [0, 0]
        winner, t_win = None, None
        maxT = rc["max_seconds"]
        xmin = np.array(self.x0) + r
        xmax = np.array(self.x1) - r
        frame = 0
        while True:
            t = frame / float(FPS)
            mult = 1.0 + 8.0 * max(0.0, (t - 0.6 * maxT) / (0.4 * maxT))
            if winner is None:
                for g, s in enumerate(self.sides):
                    acc[g] += clamp(rc[s]["spawn"](t=t), 0.5, 40) / FPS
                    while acc[g] >= 1.0:
                        acc[g] -= 1.0
                        if cnt[g] < 420:
                            x = self.rng.uniform(self.x0[g] + r + 10, self.x1[g] - r - 10)
                            b.add(x, self.ytop - 10, self.rng.uniform(-40, 40), 150, g * 3 + self.rng.randrange(3), g, t)
                            cnt[g] += 1
            margin = 2 * b.max_step() * SUB + r
            b.build_pairs(margin)
            hits = []
            for s in range(SUB):
                b.integrate(rc["gravity"], dt)
                for _ in range(2):
                    b.solve_pairs()
                    self._side_walls(xmin, xmax, e)
                    hits += self.floors(dt, e * 0.7)
                    b._bound(1, -1e9, self.ground - r, e)
            if winner is None:
                done = 0
                for g, k, spd in hits:
                    if self.active[g, k]:
                        self.hp[g, k] -= float(np.interp(spd / 100.0, self.dgrid, self.dtab)) * mult
                    if self.audio and done < 3 and spd > 250:
                        done += 1
                        self.audio.add(t + self.rng.random() / FPS, "tick", note(rc["scale"], rc["root"], F - k + 1),
                                       clamp(spd / 1800.0, 0.08, 0.5))
                load = self.loads()
                for g, s in enumerate(self.sides):
                    for k in range(F):
                        if self.active[g, k] and load[g, k] > 0:
                            self.hp[g, k] -= rc["weight"](n=int(load[g, k])) * mult / FPS
                for g, s in enumerate(self.sides):
                    for k in range(F):
                        if self.active[g, k] and self.hp[g, k] <= 0:
                            self.active[g, k] = False
                            self._break(g, k, t)
                            if k == F - 1 and winner is None:
                                winner, t_win = g, t
                if winner is None and t >= maxT:
                    broken = (F - self.active.sum(1)).tolist()
                    winner = 0 if (broken[0], -self.hp[0].sum()) >= (broken[1], -self.hp[1].sum()) else 1
                    t_win = t
                if winner is not None and self.audio:
                    for i, kk in enumerate((0, 2, 4, 7)):
                        self.audio.add(t + 0.12 * i, "pop", note(rc["scale"], rc["root"], 5 + kk), 0.6)
            self._update_debris(1.0 / FPS)
            if self.draw:
                self.writer.write(self.render(t, winner, t_win))
            frame += 1
            if winner is not None and t >= t_win + 3.2:
                break
            if frame > FPS * 120:
                raise RuntimeError("simulation did not finish")
        return {"duration": t_win, "total": t, "ended": True, "winner": rc[self.sides[winner]]["name"]}

    def _side_walls(self, xmin, xmax, e):
        b = self.b
        n = b.n
        if n == 0:
            return
        p, q = b.pos[:n], b.prev[:n]
        g = b.grp[:n]
        lo, hi = xmin[g], xmax[g]
        c = p[:, 0]
        v = c - q[:, 0]
        m = c < lo
        if m.any():
            v2 = np.where(v[m] < 0, -e * v[m], v[m])
            p[m, 0] = lo[m]
            q[m, 0] = lo[m] - v2
        c = p[:, 0]
        v = c - q[:, 0]
        m = c > hi
        if m.any():
            v2 = np.where(v[m] > 0, -e * v[m], v[m])
            p[m, 0] = hi[m]
            q[m, 0] = hi[m] - v2

    def _break(self, g, k, t):
        col = self.rc[self.sides[g]]["color"]
        for _ in range(14):
            x = self.rng.uniform(self.x0[g], self.x1[g])
            self.debris.append([x, self.yfs[k] + 9, self.rng.uniform(-300, 300), self.rng.uniform(-500, -50),
                                self.rng.uniform(14, 34), 1.0, col])
        if self.audio:
            self.audio.add(t, "crunch", 0, 0.9)

    def _update_debris(self, dt):
        for d in self.debris:
            d[0] += d[2] * dt
            d[1] += d[3] * dt
            d[3] += 2200 * dt
            d[5] -= dt * 1.2
        self.debris = [d for d in self.debris if d[5] > 0]

    def render(self, t, winner, t_win):
        rc, b, F = self.rc, self.b, self.F
        img = self.bg.copy()
        d = ImageDraw.Draw(img)
        for g, s in enumerate(self.sides):
            col = rc[s]["color"]
            x0, x1 = self.x0[g], self.x1[g]
            d.rectangle([x0 - 14, self.ytop, x0, self.ground + 14], fill=col)
            d.rectangle([x1, self.ytop, x1 + 14, self.ground + 14], fill=col)
            d.rectangle([x0 - 14, self.ground, x1 + 14, self.ground + 14], fill=mix(col, (0, 0, 0), 0.4))
            for k in range(F):
                if self.active[g, k]:
                    ratio = clamp(self.hp[g, k] / self.hp0[g, k], 0, 1)
                    yf = float(self.yfs[k])
                    d.rounded_rectangle([x0, yf, x1, yf + 20], radius=8, fill=mix((255, 60, 60), mix(col, (255, 255, 255), 0.2), ratio))
                    d.text(((x0 + x1) / 2, yf + 10), str(int(max(self.hp[g, k], 0))), font=font(20), anchor="mm",
                           fill=(255, 255, 255), stroke_width=2, stroke_fill=(0, 0, 0))
        for x, y, vx, vy, sz, life, col in self.debris:
            d.rectangle([x, y, x + sz, y + sz * 0.5], fill=mix(col, (0, 0, 0), 1 - clamp(life, 0, 1)))
        n = b.n
        off = self.sprites[0][1]
        xs = (b.pos[:n, 0] - off).astype(int).tolist()
        ys = (b.pos[:n, 1] - off).astype(int).tolist()
        for x, y, c in zip(xs, ys, b.col[:n].tolist()):
            sp = self.sprites[c][0]
            img.paste(sp, (x, y), sp)
        d = ImageDraw.Draw(img)
        label(d, (W / 2, 120), rc["title"], 74, max_w=W - 90)
        label(d, (W / 2, 215), "Which tower breaks first?", 44, stroke=3)
        for g, s in enumerate(self.sides):
            cx = (self.x0[g] + self.x1[g]) / 2
            label(d, (cx, 320), rc[s]["name"], 60, fill=rc[s]["color"])
            label(d, (cx, 378), "%d floors left" % int(self.active[g].sum()), 36, stroke=3)
            label(d, (cx, 1560), "HP = " + rc[s]["hp"].text, 34, stroke=3, max_w=420)
        if winner is not None:
            label(d, (W / 2, 900), "%s WINS!" % rc[self.sides[winner]]["name"], 130, fill=rc[self.sides[winner]]["color"], stroke=8, max_w=W - 80)
        return img


SIMS = {"tower_race": TowerSim, "circle_burst": BurstSim, "press_burst": BurstSim}


# ----------------------------------------------------------------------------
# Render, QA, Telegram, History
# ----------------------------------------------------------------------------
def run_cmd(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError("command failed: %s\n%s" % (" ".join(cmd[:3]), p.stderr[-500:]))
    return p.stdout


def get_sim(kind):
    if kind == "neon_tower":
        import neon_tower
        return neon_tower.NeonSim
    if kind in EXTRA_SIMS:
        mod_name, cls_name = EXTRA_SIMS[kind]
        mod = __import__(mod_name)
        return getattr(mod, cls_name)
    return SIMS[kind]


def render_video(rc, out_path):
    cls = get_sim(rc["kind"])
    if hasattr(cls, "prepare"):
        info = cls.prepare(rc)
    else:
        info = cls(rc, draw=False).run()
        rc["tscale"] = clamp(rc["target"] / max(info["duration"], 3.0), 0.2, 5.0)
    tmp_v, tmp_a = out_path + ".video.mp4", out_path + ".audio.wav"
    audio = cls.make_audio(rc) if hasattr(cls, "make_audio") else Audio(rc["seed"])
    writer = Writer(tmp_v, size=(getattr(cls, "OUT_W", OUT_W), getattr(cls, "OUT_H", OUT_H)),
                    fps=getattr(cls, "OUT_FPS", FPS), crf=getattr(cls, "CRF", 22), maxrate=getattr(cls, "MAXRATE", None))
    try:
        info = cls(rc, draw=True, writer=writer, audio=audio).run()
    finally:
        try:
            writer.close()
        except Exception:
            pass
    audio.save(tmp_a, info["total"])
    run_cmd([FFMPEG, "-y", "-loglevel", "error", "-i", tmp_v, "-i", tmp_a, "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
             "-ac", "2", "-shortest", "-movflags", "+faststart", out_path])
    for p in (tmp_v, tmp_a):
        if os.path.exists(p):
            os.remove(p)
    if os.path.getsize(out_path) > 45 * 1024 * 1024:
        small = out_path + ".small.mp4"
        run_cmd([FFMPEG, "-y", "-loglevel", "error", "-i", out_path, "-c:v", "libx264", "-crf", "30", "-preset", "veryfast",
                 "-c:a", "copy", "-movflags", "+faststart", small])
        os.replace(small, out_path)
    return info


def qa(path, info):
    if not os.path.exists(path) or os.path.getsize(path) < 50_000:
        raise RuntimeError("video file is missing or too small")
    dur = float(run_cmd([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).strip())
    if not 8 <= dur <= 58:
        raise RuntimeError("video length %.1fs is outside 8-58 seconds" % dur)
    if not info.get("ended"):
        raise RuntimeError("the ending (burst / winner) never happened")
    return dur


def tg(method, **kw):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    files = kw.pop("files", None)
    r = requests.post("https://api.telegram.org/bot%s/%s" % (token, method), data=dict(chat_id=chat, **kw), files=files, timeout=600)
    r.raise_for_status()
    return True


def send_video(path, caption):
    with open(path, "rb") as f:
        return tg("sendVideo", caption=caption[:1000], supports_streaming="true", files={"video": f})


def load_history():
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            h = json.load(f)
            return h if isinstance(h, list) else []
    except Exception:
        return []


def save_history(h):
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(h[-80:], f, indent=1)


def formulas_text(rc):
    if rc["kind"] == "neon_tower":
        return "hp=%s | left %s: %s | right %s: %s | winner=%s" % (
            rc["hp"].text, rc["left"]["rule"], rc["left"]["power_step"].text, rc["right"]["rule"], rc["right"]["power_step"].text, rc["winner"])
    if rc["kind"] == "tower_race":
        return "left hp=%s | right hp=%s | damage=%s | weight=%s" % (rc["left"]["hp"].text, rc["right"]["hp"].text, rc["damage"].text, rc["weight"].text)
    return "growth=%s tick=%.2f" % (rc["growth"].text, rc["tick"])


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def main():
    today = datetime.date.today()
    arg_kind = sys.argv[1].strip() if len(sys.argv) > 1 else ""
    kind = arg_kind if arg_kind in KINDS else ROTATION[today.toordinal() % len(ROTATION)]
    history = load_history()

    # Run-unique seed so multiple runs on the same day still get different recipes/colors
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    run_salt = int(run_id[-6:]) if run_id.isdigit() else int(time.time()) % 100000
    seed = int(today.strftime("%Y%m%d")) * 100 + (len(history) % 97) * 7 + (run_salt % 997)

    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, "%s_%s.mp4" % (today.isoformat(), kind))
    rc, last_error = None, None
    for attempt in range(1, 5):
        try:
            rng = random.Random(seed + attempt * 31)
            raw = None
            used_manual = False
            manual = os.environ.get("RECIPE_JSON", "").strip()
            if manual and attempt == 1:
                raw = json_from(manual)
                used_manual = True
                print("Using the recipe you pasted.")
            elif attempt <= 3:
                raw = ask_ai(kind, history, last_error)
            if raw is None:
                raw = fallback_recipe(kind, rng, history)
            rc = clean_recipe(kind, raw, rng)
            if kind == "neon_tower" and not used_manual and attempt <= 3:
                dup_reason = is_duplicate_neon(rc, history)
                if dup_reason:
                    raise ValueError("Recipe repeated history (%s). Pick completely new rules, colors, and hook." % dup_reason)
            rc["seed"] = seed + attempt * 13
            print("Attempt %d: %s - %s (colors: %s vs %s, bg: %s/%s)" % (
                attempt, kind, rc["title"],
                rgb2hex(rc["left"]["color"]) if kind == "neon_tower" else "-",
                rgb2hex(rc["right"]["color"]) if kind == "neon_tower" else "-",
                rgb2hex(rc["bg"][0]), rc.get("bg_style", "clean"),
            ))
            info = render_video(rc, out)
            dur = qa(out, info)
            print("Video ready: %s (%.1fs)" % (out, dur))
            break
        except Exception as e:
            last_error = "%s: %s" % (type(e).__name__, e)
            print("Attempt %d failed: %s" % (attempt, last_error))
            traceback.print_exc()
            rc = None
    if rc is None:
        try:
            tg("sendMessage", text="Today's video failed after 4 attempts. Last error: %s" % last_error)
        except Exception:
            pass
        sys.exit(1)

    caption = "%s\n\n%s\n\n%s" % (rc["title"], rc["caption"], " ".join(rc["hashtags"]))
    entry = {"date": today.isoformat(), "kind": kind, "title": rc["title"], "formulas": formulas_text(rc)}
    if kind == "neon_tower":
        entry.update({
            "left_name": rc["left"]["name"],
            "right_name": rc["right"]["name"],
            "left_color": rgb2hex(rc["left"]["color"]),
            "right_color": rgb2hex(rc["right"]["color"]),
            "rule_sig": neon_rule_sig(rc),
            "hook_main": rc["hook"]["main"],
            "bg": [rgb2hex(c) for c in rc["bg"]],
        })
    history.append(entry)
    save_history(history)
    try:
        if send_video(out, caption):
            print("Sent to Telegram.")
        else:
            print("Telegram is not set up (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID). Video saved in the output folder.")
    except Exception as e:
        print("Could not send to Telegram: %s" % e)
        sys.exit(1)


if __name__ == "__main__":
    main()