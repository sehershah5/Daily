"""
neon_tower.py - your "D PHYSICS" 100% real-math tower race, running without a window.

This is your newest tower code (same logo, hook banner, neon balls, shake, crown,
glass sound and win chime, same exact physics numbers) updated so a robot can run it
every day with fresh recipes, colors, and dark background themes:
  1. No window and no screen recording: every frame goes straight into FFmpeg.
  2. The floor-HP ladder, the colors, the names, the ball-count rule, the power rule,
     and the dark background theme of each race come from a daily "recipe".
  3. A math planner (your blueprint) sets the numbers so the race is neck-to-neck and
     the loser has 5-10% HP left on the final floor. A quick test run (no pictures)
     checks it with the real physics and fixes the numbers before the video is drawn.

There are NO fake timers: every floor breaks only because
    floor_hp -= floor_hits * per_ball_power
exactly like your code.

daily.py imports this file by itself. You do not run it directly.
"""
import math
import os
import random
import time
import wave

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import numpy as np
import pygame

# ----------------------------------------------------------------------------
# Your exact constants
# ----------------------------------------------------------------------------
RENDER_W, RENDER_H = 1440, 2560
FPS = 60                              # physics always 60 per second
GRAVITY = 0.5
FLOOR_BOUNCE_VY = -10.25
CEILING_RESTITUTION = 1.0
WALL_RESTITUTION = 0.94
BALL_RADIUS = 5
MAX_FLOORS = 20

BG_COLOR = (4, 4, 10)
GRID_LINE_COLOR = (46, 54, 78)
TEXT_WHITE = (248, 250, 255)
TEXT_INACTIVE = (182, 192, 214)
TEXT_MUTED = (180, 188, 210)
HOOK_BADGE_BG = (240, 246, 255)
HOOK_BADGE_TEXT = (10, 14, 26)
WIN_GOLD = (255, 220, 75)

TOWER_W = 570
TOWER_TOP = 682
FLOOR_H = 74
LEFT_TOWER_X = 105
RIGHT_TOWER_X = RENDER_W - 105 - TOWER_W
SHAKE_PAD = 44
LOGO_SCALE = RENDER_W / 1080.0

HOOK_CENTER_Y = 1720
HOOK_POP_IN_SEC = 0.28
HOOK_HOLD_END_SEC = 2.55
HOOK_END_SEC = 3.25

ENDING_SECONDS = 4.0                  # winner screen after the win
MAX_BALLS = int(os.environ.get("MAX_BALLS") or 2500)   # most balls on one tower (your limit is 10,000)


def _env_size():
    try:
        w, h = (os.environ.get("NEON_OUT") or "1440x2560").lower().split("x")
        return int(w), int(h)
    except Exception:
        return 1440, 2560


OUT_W, OUT_H = _env_size()            # video size. Change with the NEON_OUT variable, e.g. 1080x1920
OUT_FPS = 30 if (os.environ.get("NEON_FPS") or "60") == "30" else 60

# ----------------------------------------------------------------------------
# Fonts
# ----------------------------------------------------------------------------
_FONT_FILES = {
    "bold": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
             "C:/Windows/Fonts/arialbd.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"],
    "mono": ["/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", "/usr/share/fonts/dejavu/DejaVuSansMono-Bold.ttf",
             "C:/Windows/Fonts/consolab.ttf", "/System/Library/Fonts/Menlo.ttc"],
}


def _font(kind, size):
    for p in _FONT_FILES[kind]:
        if os.path.exists(p):
            try:
                return pygame.font.Font(p, int(size))
            except Exception:
                pass
    try:
        names = "arial,dejavusans" if kind == "bold" else "consolas,dejavusansmono"
        return pygame.font.SysFont(names, int(size), bold=True)
    except Exception:
        return pygame.font.Font(None, int(size))


font_logo = font_title = font_sub = font_stat_main = font_stat_sub = None
font_floor_inactive = font_floor_active = font_congrats = font_bottom_q = font_timer_val = font_win_badge = None
font_hook_badge = font_hook_main = font_hook_sub = None


def init_fonts():
    global font_logo, font_title, font_sub, font_stat_main, font_stat_sub, font_floor_inactive, font_floor_active
    global font_congrats, font_bottom_q, font_timer_val, font_win_badge, font_hook_badge, font_hook_main, font_hook_sub
    pygame.font.init()
    font_logo = _font("mono", 56 * LOGO_SCALE)
    font_title = _font("bold", 52)
    font_sub = _font("bold", 31)
    font_stat_main = _font("bold", 34)
    font_stat_sub = _font("bold", 25)
    font_floor_inactive = _font("bold", 22)
    font_floor_active = _font("bold", 38)
    font_congrats = _font("bold", 40)
    font_bottom_q = _font("bold", 48)
    font_timer_val = _font("bold", 42)
    font_win_badge = _font("bold", 44)
    font_hook_badge = _font("bold", 32)
    font_hook_main = _font("bold", 68)
    font_hook_sub = _font("bold", 37)


def _make_bg_surface(bg_pair, style, seed, grid_col):
    surf = pygame.Surface((RENDER_W, RENDER_H))
    top = np.array(bg_pair[0], dtype=np.float32)
    bot = np.array(bg_pair[1], dtype=np.float32)
    t = np.linspace(0.0, 1.0, RENDER_H)[:, None]
    col_rows = (top * (1.0 - t) + bot * t).astype(np.uint8)
    arr = np.repeat(col_rows[None, :, :], RENDER_W, axis=0)
    pygame.surfarray.blit_array(surf, arr)

    if style == "stars":
        srng = random.Random(seed + 4242)
        for _ in range(95):
            sx = srng.randint(0, RENDER_W - 1)
            sy = srng.randint(0, RENDER_H - 1)
            rad = srng.choice([1, 1, 2, 2, 3])
            bright = srng.randint(55, 130)
            pygame.draw.circle(surf, (bright, bright + 8, min(255, bright + 24)), (sx, sy), rad)
    elif style == "grid":
        step = 96
        line_col = tuple(int(c * 0.55) for c in grid_col)
        for gx in range(0, RENDER_W, step):
            pygame.draw.line(surf, line_col, (gx, 0), (gx, RENDER_H), 1)
        for gy in range(0, RENDER_H, step):
            pygame.draw.line(surf, line_col, (0, gy), (RENDER_W, gy), 1)
    return surf


_BALL_CACHE = {}
_BORDER_CACHE = {}
_UNDER_GLOW_CACHE = {}
_ACTIVE_BARRIER_CACHE = {}
_LOGO_BG_CACHE = {}
_HOOK_CARD_CACHE = {}


def fit_text_surface(font, text, color, max_w):
    surf = font.render(text, True, color)
    if surf.get_width() > max_w:
        scale_f = max_w / surf.get_width()
        surf = pygame.transform.smoothscale(
            surf, (max(1, int(surf.get_width() * scale_f)), max(1, int(surf.get_height() * scale_f)))
        )
    return surf


def format_full_words(n, decimals=2):
    n = int(n)
    if n < 1_000_000:
        return f"{n:,}"
    units = [
        (10**21, "Sextillion"),
        (10**18, "Quintillion"),
        (10**15, "Quadrillion"),
        (10**12, "Trillion"),
        (10**9, "Billion"),
        (10**6, "Million"),
    ]
    for threshold, name in units:
        if n >= threshold:
            val = n / threshold
            formatted = f"{val:.{decimals}f}".rstrip("0").rstrip(".")
            return f"{formatted} {name}"
    return f"{n:,}"


def fmt_power(d):
    """Power per ball on screen. Small numbers may have decimals (for example 1.043)."""
    if d >= 1000:
        return format_full_words(d)
    return ("%.4g" % d)


def draw_d_physics_logo(surface, center_x, center_y, scale=1.0, time_sec=0.0):
    CYAN = (0, 240, 255)
    PURPLE = (185, 90, 255)
    WHITE = (245, 250, 255)
    BG_DARK = (14, 14, 28)

    w = int(780 * scale)
    h = int(136 * scale)
    rect = pygame.Rect(center_x - w // 2, center_y - h // 2, w, h)

    bg_key = (w, h, round(scale, 3))
    if bg_key not in _LOGO_BG_CACHE:
        bg_surf = pygame.Surface((w + 50, h + 50), pygame.SRCALPHA)
        local_rect = pygame.Rect(25, 25, w, h)
        for i, alpha in [(20, 28), (12, 50), (5, 90)]:
            glow_rect = pygame.Rect(25 - i, 25 - i, w + i * 2, h + i * 2)
            pygame.draw.rect(
                bg_surf, (*CYAN, alpha), glow_rect,
                width=max(2, int(3 * scale)), border_radius=int((h + i * 2) // 2)
            )
        pygame.draw.rect(bg_surf, BG_DARK, local_rect, border_radius=h // 2)
        pygame.draw.rect(bg_surf, CYAN, local_rect, width=max(3, int(4 * scale)), border_radius=h // 2)
        inner_rect = local_rect.inflate(-int(12 * scale), -int(12 * scale))
        pygame.draw.rect(
            bg_surf, PURPLE, inner_rect,
            width=max(2, int(2 * scale)), border_radius=inner_rect.height // 2
        )
        _LOGO_BG_CACHE[bg_key] = bg_surf

    surface.blit(_LOGO_BG_CACHE[bg_key], (rect.x - 25, rect.y - 25))

    def draw_atom(ax, ay, direction=1):
        rx, ry = int(34 * scale), int(13 * scale)
        for angle_deg in [0, 60, 120]:
            orb_surf = pygame.Surface((rx * 2 + 8, rx * 2 + 8), pygame.SRCALPHA)
            pygame.draw.ellipse(
                orb_surf, (*PURPLE, 225),
                (4, rx - ry + 4, rx * 2, ry * 2), max(2, int(3 * scale))
            )
            rot_orb = pygame.transform.rotate(orb_surf, angle_deg + (time_sec * 45 * direction))
            surface.blit(rot_orb, rot_orb.get_rect(center=(ax, ay)))
        pygame.draw.circle(surface, CYAN, (ax, ay), max(3, int(6 * scale)))

    draw_atom(rect.left + int(78 * scale), center_y, direction=-1)
    draw_atom(rect.right - int(78 * scale), center_y, direction=1)

    title_str = "D PHYSICS"
    shadow_surf = font_logo.render(title_str, True, (0, 140, 180))
    title_surf = font_logo.render(title_str, True, WHITE)
    title_rect = title_surf.get_rect(center=(center_x, center_y))
    surface.blit(shadow_surf, (title_rect.x + 3, title_rect.y + 3))
    surface.blit(title_surf, title_rect)


def get_hook_card(hook, left_color, right_color):
    key = (hook["badge"], hook["main"], hook["sub"], left_color, right_color)
    if key in _HOOK_CARD_CACHE:
        return _HOOK_CARD_CACHE[key]

    card_w, card_h = 1140, 276
    pad = 24
    surf = pygame.Surface((card_w + pad * 2, card_h + pad * 2), pygame.SRCALPHA)
    full_w, full_h = surf.get_size()
    mid_x = full_w // 2
    card_rect = pygame.Rect(pad, pad, card_w, card_h)

    surf.set_clip(pygame.Rect(0, 0, mid_x, full_h))
    for exp, alpha, lw in [(16, 28, 14), (9, 58, 10), (3, 110, 6)]:
        r = card_rect.inflate(exp * 2, exp * 2)
        pygame.draw.rect(surf, (*left_color, alpha), r, width=lw, border_radius=44)

    surf.set_clip(pygame.Rect(mid_x, 0, full_w - mid_x, full_h))
    for exp, alpha, lw in [(16, 28, 14), (9, 58, 10), (3, 110, 6)]:
        r = card_rect.inflate(exp * 2, exp * 2)
        pygame.draw.rect(surf, (*right_color, alpha), r, width=lw, border_radius=44)
    surf.set_clip(None)

    pygame.draw.rect(surf, (8, 10, 22, 238), card_rect, border_radius=36)

    surf.set_clip(pygame.Rect(0, 0, mid_x, full_h))
    pygame.draw.rect(surf, left_color, card_rect, width=6, border_radius=36)
    surf.set_clip(pygame.Rect(mid_x, 0, full_w - mid_x, full_h))
    pygame.draw.rect(surf, right_color, card_rect, width=6, border_radius=36)
    surf.set_clip(None)

    badge_txt = fit_text_surface(font_hook_badge, hook["badge"], HOOK_BADGE_TEXT, card_w - 200)
    badge_rect = badge_txt.get_rect(center=(mid_x, pad + 52))
    pill_rect = badge_rect.inflate(44, 16)
    pygame.draw.rect(surf, HOOK_BADGE_BG, pill_rect, border_radius=24)
    surf.blit(badge_txt, badge_rect)

    main_shadow = fit_text_surface(font_hook_main, hook["main"], (0, 0, 0), card_w - 80)
    main_txt = fit_text_surface(font_hook_main, hook["main"], TEXT_WHITE, card_w - 80)
    main_rect = main_txt.get_rect(center=(mid_x, pad + 144))
    surf.blit(main_shadow, (main_rect.x + 4, main_rect.y + 4))
    surf.blit(main_txt, main_rect)

    sub_txt = fit_text_surface(font_hook_sub, hook["sub"], (220, 232, 250), card_w - 80)
    sub_rect = sub_txt.get_rect(center=(mid_x, pad + 224))
    surf.blit(sub_txt, sub_rect)

    _HOOK_CARD_CACHE[key] = surf
    return surf


def draw_hook_banner(surface, elapsed_sec, hook, left_color, right_color):
    if elapsed_sec >= HOOK_END_SEC:
        return

    if elapsed_sec < HOOK_POP_IN_SEC:
        u = max(0.0, elapsed_sec / HOOK_POP_IN_SEC)
        ease = 1.0 - (1.0 - u) ** 3
        scale = 0.72 + 0.28 * ease
        alpha = int(255 * ease)
        offset_y = int(42 * (1.0 - ease))
    elif elapsed_sec < HOOK_HOLD_END_SEC:
        scale = 1.0 + 0.022 * math.sin((elapsed_sec - HOOK_POP_IN_SEC) * 7.5)
        alpha = 255
        offset_y = 0
    else:
        u = min(1.0, (elapsed_sec - HOOK_HOLD_END_SEC) / (HOOK_END_SEC - HOOK_HOLD_END_SEC))
        ease = u * u
        scale = 1.0 - 0.08 * ease
        alpha = max(0, int(255 * (1.0 - ease)))
        offset_y = int(-240 * ease)

    if alpha <= 2:
        return

    base_card = get_hook_card(hook, left_color, right_color)
    if abs(scale - 1.0) > 0.004:
        nw = max(1, int(base_card.get_width() * scale))
        nh = max(1, int(base_card.get_height() * scale))
        card = pygame.transform.smoothscale(base_card, (nw, nh))
    else:
        card = base_card.copy()

    if alpha < 255:
        fade_surf = pygame.Surface(card.get_size(), pygame.SRCALPHA)
        fade_surf.fill((255, 255, 255, alpha))
        card.blit(fade_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)

    rect = card.get_rect(center=(RENDER_W // 2, HOOK_CENTER_Y + offset_y))
    surface.blit(card, rect)


def get_neon_ball_sprite(color, radius):
    key = (color, radius)
    if key in _BALL_CACHE:
        return _BALL_CACHE[key]

    halo_r = int(radius * 3.0)
    size = halo_r * 2 + 4
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    c = (size // 2, size // 2)

    glow_layers = [
        (radius * 2.8, 16),
        (radius * 2.2, 32),
        (radius * 1.75, 58),
        (radius * 1.38, 102),
        (radius * 1.14, 162),
    ]
    for r_val, alpha in glow_layers:
        pygame.draw.circle(surf, (*color, alpha), c, max(1, int(round(r_val))))

    pygame.draw.circle(surf, (*color, 255), c, radius)
    hot_mid = (
        min(255, int(color[0] * 0.4 + 165)),
        min(255, int(color[1] * 0.4 + 165)),
        min(255, int(color[2] * 0.4 + 165)),
        245,
    )
    pygame.draw.circle(surf, hot_mid, c, max(1, int(radius * 0.72)))
    pygame.draw.circle(surf, (255, 255, 255, 255), c, max(1, int(radius * 0.44)))

    _BALL_CACHE[key] = surf
    return surf


def draw_neon_rect_border(surface, rect, color, main_width=4):
    pad = 18
    key = (rect.w, rect.h, color, main_width)
    if key not in _BORDER_CACHE:
        glow_surf = pygame.Surface((rect.w + pad * 2, rect.h + pad * 2), pygame.SRCALPHA)
        for expand, alpha, lw in [(12, 22, 10), (6, 48, 6), (2, 95, 4)]:
            g_rect = pygame.Rect(
                pad - expand, pad - expand,
                rect.w + expand * 2, rect.h + expand * 2
            )
            pygame.draw.rect(glow_surf, (*color, alpha), g_rect, width=lw, border_radius=6)
        pygame.draw.rect(glow_surf, color, (pad, pad, rect.w, rect.h), width=main_width)
        _BORDER_CACHE[key] = glow_surf

    surface.blit(_BORDER_CACHE[key], (rect.x - pad, rect.y - pad))


def draw_active_floor_under_glow(surface, x, w, floor_y, color):
    glow_h = 28
    key = (w, color)
    if key not in _UNDER_GLOW_CACHE:
        strip = pygame.Surface((w - 8, glow_h), pygame.SRCALPHA)
        for row in range(glow_h):
            t = (row + 1) / glow_h
            alpha = int(58 * (t ** 2))
            pygame.draw.line(strip, (*color, alpha), (0, row), (w - 8, row), 1)
        _UNDER_GLOW_CACHE[key] = strip

    surface.blit(_UNDER_GLOW_CACHE[key], (x + 4, floor_y - glow_h))


def draw_active_floor_border_and_hp(surface, x, w, floor_top_y, line_y, color, hp_str):
    cx = x + w // 2
    pad = 24
    row_h = line_y - floor_top_y

    barrier_key = (w, row_h, color)
    if barrier_key not in _ACTIVE_BARRIER_CACHE:
        fx_surf = pygame.Surface((w + pad * 2, row_h + pad * 2), pygame.SRCALPHA)
        local_top = pad
        local_bot = pad + row_h
        local_left = pad
        local_right = pad + w

        for lw, alpha in [(16, 38), (10, 86), (6, 180)]:
            pygame.draw.line(fx_surf, (*color, alpha), (local_left, local_top), (local_left, local_bot), lw)
            pygame.draw.line(fx_surf, (*color, alpha), (local_right, local_top), (local_right, local_bot), lw)

        for h_bar, alpha, rad in [(24, 44, 12), (16, 92, 8), (10, 215, 5)]:
            bar_rect = pygame.Rect(local_left - 4, local_bot - h_bar // 2, w + 8, h_bar)
            pygame.draw.rect(fx_surf, (*color, alpha), bar_rect, border_radius=rad)

        core_rect = pygame.Rect(local_left - 2, local_bot - 2, w + 4, 4)
        pygame.draw.rect(fx_surf, (255, 255, 255, 245), core_rect, border_radius=2)
        _ACTIVE_BARRIER_CACHE[barrier_key] = fx_surf

    surface.blit(_ACTIVE_BARRIER_CACHE[barrier_key], (x - pad, floor_top_y - pad))

    t_surf = fit_text_surface(font_floor_active, hp_str, TEXT_WHITE, w - 48)
    shadow_surf = fit_text_surface(font_floor_active, hp_str, (0, 0, 0), w - 48)
    t_rect = t_surf.get_rect(center=(cx, line_y))
    pill_rect = t_rect.inflate(36, 14)

    pill_glow = pygame.Surface((pill_rect.w + 26, pill_rect.h + 26), pygame.SRCALPHA)
    for exp, alpha, lw in [(8, 46, 6), (4, 98, 4)]:
        pg_rect = pygame.Rect(13 - exp, 13 - exp, pill_rect.w + exp * 2, pill_rect.h + exp * 2)
        pygame.draw.rect(pill_glow, (*color, alpha), pg_rect, width=lw, border_radius=18)
    surface.blit(pill_glow, (pill_rect.x - 13, pill_rect.y - 13))

    pygame.draw.rect(surface, (6, 8, 16), pill_rect, border_radius=14)
    pygame.draw.rect(surface, color, pill_rect, width=4, border_radius=14)
    surface.blit(shadow_surf, (t_rect.x + 2, t_rect.y + 2))
    surface.blit(t_surf, t_rect)


# ----------------------------------------------------------------------------
# Physics (your exact code; random numbers come from a seeded generator)
# ----------------------------------------------------------------------------
class PhysicsBall:
    __slots__ = ("x", "y", "vx", "vy", "color", "radius", "rng")

    def __init__(self, x, y, vx, vy, color, radius, rng):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.color = color
        self.radius = radius
        self.rng = rng

    def update(self, left_x, right_x, top_y, bottom_y):
        self.vy += GRAVITY
        self.x += self.vx
        self.y += self.vy

        hit_floor = False

        if self.x - self.radius <= left_x:
            self.x = left_x + self.radius
            self.vx = abs(self.vx) * WALL_RESTITUTION
        elif self.x + self.radius >= right_x:
            self.x = right_x - self.radius
            self.vx = -abs(self.vx) * WALL_RESTITUTION

        if self.y - self.radius <= top_y:
            self.y = top_y + self.radius
            self.vy = abs(self.vy) * CEILING_RESTITUTION

        if self.y + self.radius >= bottom_y:
            self.y = bottom_y - self.radius
            self.vy = FLOOR_BOUNCE_VY
            self.vx += self.rng.uniform(-1.2, 1.2)
            self.vx = max(-13.0, min(13.0, self.vx))
            hit_floor = True

        return hit_floor

    def collide(self, other):
        dx = self.x - other.x
        dy = self.y - other.y
        min_d = self.radius + other.radius
        dist_sq = dx * dx + dy * dy
        if 0 < dist_sq < min_d * min_d:
            dist = math.sqrt(dist_sq)
            nx, ny = dx / dist, dy / dist
            rel_vx = self.vx - other.vx
            rel_vy = self.vy - other.vy
            vel_n = rel_vx * nx + rel_vy * ny
            if vel_n < 0:
                self.vx -= vel_n * nx
                self.vy -= vel_n * ny
                other.vx += vel_n * nx
                other.vy += vel_n * ny

            overlap = (min_d - dist) * 0.5
            self.x += nx * overlap
            self.y += ny * overlap
            other.x -= nx * overlap
            other.y -= ny * overlap


class Tower:
    def __init__(self, x, name, accent, label, hp_list, balls_list, power_list, rng, vrng, grid_color=GRID_LINE_COLOR):
        self.x = x
        self.w = TOWER_W
        self.label_name = name
        self.label = label                              # rule text such as "x3 Power/Floor"
        self.short = label.split("/")[0].strip().upper()
        self.accent = accent
        self.grid_color = grid_color
        self.ball_radius = BALL_RADIUS
        self.F = len(hp_list)
        self.tower_h = FLOOR_H * self.F
        self.rng = rng                                  # physics random numbers
        self.vrng = vrng                                # picture-only random numbers (shake)

        self.balls_list = balls_list                    # balls on each floor (and after the last one)
        self.power_list = power_list                    # power per ball on each floor (and after the last one)
        self.ball_count = int(balls_list[0])
        self.per_ball_power = power_list[0]

        self.floor_idx = 0
        self.floor_max_hp = list(hp_list)
        self.floor_hp = [float(h) for h in hp_list]
        self.finished = False
        self.finish_time = None
        self.break_times = []
        self.total_hits = 0

        self.flash_timer = 0.0
        self.shake_timer = 0.0
        self.shake_duration = 0.14
        self.shake_strength = 0.0
        self._shake_surf = None

        self.balls = []
        self._spawn_balls()

    def _spawn_balls(self):
        self.balls = []
        chamber_top = TOWER_TOP
        chamber_bottom = TOWER_TOP + FLOOR_H
        r = self.ball_radius
        for _ in range(self.ball_count):
            bx = self.rng.uniform(self.x + r + 8, self.x + self.w - r - 8)
            by = self.rng.uniform(chamber_top + r + 6, chamber_bottom - r - 6)
            vx = self.rng.uniform(-7.5, 7.5)
            vy = self.rng.uniform(-4.0, 3.5)
            self.balls.append(PhysicsBall(bx, by, vx, vy, self.accent, r, self.rng))

    def _resize_balls(self):
        """The ball-count rule changed the number of balls: add or remove real balls."""
        want = self.ball_count
        r = self.ball_radius
        if want > len(self.balls):
            bottom = TOWER_TOP + (self.floor_idx + 1) * FLOOR_H
            for _ in range(want - len(self.balls)):
                bx = self.rng.uniform(self.x + r + 8, self.x + self.w - r - 8)
                by = self.rng.uniform(bottom - FLOOR_H + r + 4, bottom - r - 4)
                self.balls.append(PhysicsBall(bx, by, self.rng.uniform(-7.5, 7.5), self.rng.uniform(-4.0, 3.5),
                                              self.accent, r, self.rng))
        elif want < len(self.balls):
            for idx in sorted(self.rng.sample(range(len(self.balls)), len(self.balls) - want), reverse=True):
                self.balls.pop(idx)

    def _trigger_visual_shake(self, broken_floor_idx):
        F = self.F
        if broken_floor_idx < 6:
            dur, strength = 0.08, 4.0
        elif broken_floor_idx < 14:
            dur, strength = 0.13, 7.0
        elif broken_floor_idx < F - 1:
            dur, strength = 0.17, 10.0
        else:
            dur, strength = 0.24, 13.5
        self.shake_duration = dur
        self.shake_timer = dur
        self.shake_strength = strength

    def _header_lines(self):
        n_txt = f"{self.ball_count:,}"
        line1 = f"{n_txt} Balls | {fmt_power(self.per_ball_power)}/Hit"
        line2 = f"{self.label} | Broken {self.floor_idx}/{self.F}"
        return line1, line2

    def _resolve_collisions_fast(self):
        n = len(self.balls)
        if n <= 1:
            return
        cell_size = max(14, self.ball_radius * 2 + 2)
        grid = {}
        for idx, b in enumerate(self.balls):
            gx = int((b.x - self.x) // cell_size)
            gy = int((b.y - TOWER_TOP) // cell_size)
            grid.setdefault((gx, gy), []).append(idx)

        for (gx, gy), cell_indices in grid.items():
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    neighbor = grid.get((gx + dx, gy + dy))
                    if not neighbor:
                        continue
                    for i in cell_indices:
                        bi = self.balls[i]
                        for j in neighbor:
                            if j > i:
                                bi.collide(self.balls[j])

    def update(self, dt, elapsed_time):
        if self.flash_timer > 0:
            self.flash_timer = max(0.0, self.flash_timer - dt)
        if self.shake_timer > 0:
            self.shake_timer = max(0.0, self.shake_timer - dt)

        chamber_top = TOWER_TOP
        if self.finished:
            chamber_bottom = TOWER_TOP + self.tower_h
            for b in self.balls:
                b.update(self.x, self.x + self.w, chamber_top, chamber_bottom)
            self._resolve_collisions_fast()
            return

        chamber_bottom = TOWER_TOP + (self.floor_idx + 1) * FLOOR_H

        floor_hits = 0
        for b in self.balls:
            if b.update(self.x, self.x + self.w, chamber_top, chamber_bottom):
                floor_hits += 1

        self._resolve_collisions_fast()

        if floor_hits > 0:
            # 100% PURE REAL MATH DAMAGE - zero fake duration lists!
            self.total_hits += floor_hits
            self.floor_hp[self.floor_idx] -= floor_hits * self.per_ball_power

            if self.floor_hp[self.floor_idx] <= 0:
                self.floor_hp[self.floor_idx] = 0
                broken_idx = self.floor_idx
                self.break_times.append(elapsed_time)
                self.floor_idx += 1
                nxt = min(self.floor_idx, len(self.power_list) - 1)
                self.per_ball_power = self.power_list[nxt]
                self.ball_count = int(self.balls_list[nxt])
                self.flash_timer = 0.14
                self._trigger_visual_shake(broken_idx)
                if self.floor_idx >= self.F:
                    self.finished = True
                    self.finish_time = elapsed_time
                else:
                    self._resize_balls()

    def draw(self, surface, is_winner=False):
        F = self.F
        cx_world = self.x + self.w // 2
        line1, line2 = self._header_lines()

        s1 = fit_text_surface(font_stat_main, line1, self.accent, self.w + 36)
        surface.blit(s1, s1.get_rect(center=(cx_world, 562)))

        s2 = fit_text_surface(font_stat_sub, line2, self.accent, self.w + 40)
        surface.blit(s2, s2.get_rect(center=(cx_world, 620)))

        shaking = self.shake_timer > 0 and self.shake_duration > 0
        if shaking:
            if self._shake_surf is None:
                self._shake_surf = pygame.Surface((TOWER_W + SHAKE_PAD * 2, self.tower_h + SHAKE_PAD * 2), pygame.SRCALPHA)
            ratio = self.shake_timer / self.shake_duration
            ox = int(round(self.vrng.uniform(-1.0, 1.0) * self.shake_strength * ratio))
            oy = int(round(self.vrng.uniform(-0.6, 0.6) * self.shake_strength * ratio))
            target = self._shake_surf
            target.fill((0, 0, 0, 0))
            draw_x = SHAKE_PAD
            draw_top = SHAKE_PAD
        else:
            ox = oy = 0
            target = surface
            draw_x = self.x
            draw_top = TOWER_TOP

        cx = draw_x + self.w // 2
        ball_shift_x = draw_x - self.x
        ball_shift_y = draw_top - TOWER_TOP

        tower_rect = pygame.Rect(draw_x, draw_top, self.w, self.tower_h)
        pygame.draw.rect(target, BG_COLOR, tower_rect)

        if self.flash_timer > 0 and not self.finished:
            fy = draw_top + self.floor_idx * FLOOR_H
            flash_surf = pygame.Surface((self.w, FLOOR_H), pygame.SRCALPHA)
            flash_surf.fill((*self.accent, 68))
            target.blit(flash_surf, (draw_x, fy))

        draw_neon_rect_border(target, tower_rect, self.accent, main_width=4)

        if not self.finished and self.floor_idx < F:
            active_line_y = draw_top + (self.floor_idx + 1) * FLOOR_H
            draw_active_floor_under_glow(target, draw_x, self.w, active_line_y, self.accent)

        sprite = get_neon_ball_sprite(self.accent, self.ball_radius)
        sw_half = sprite.get_width() // 2
        sh_half = sprite.get_height() // 2
        for b in self.balls:
            target.blit(sprite, (int(b.x + ball_shift_x) - sw_half, int(b.y + ball_shift_y) - sh_half))

        for i in range(self.floor_idx + 1, F):
            line_y = draw_top + (i + 1) * FLOOR_H
            hp_str = format_full_words(self.floor_max_hp[i])
            t_surf = fit_text_surface(font_floor_inactive, hp_str, TEXT_INACTIVE, self.w - 92)
            t_rect = t_surf.get_rect(center=(cx, line_y))
            cutout_rect = pygame.Rect(t_rect.left - 10, t_rect.top - 2, t_rect.width + 20, t_rect.height + 4)

            if i < F - 1:
                pygame.draw.line(target, self.grid_color, (draw_x + 4, line_y), (draw_x + self.w - 4, line_y), 2)

            pygame.draw.rect(target, BG_COLOR, cutout_rect)
            target.blit(t_surf, t_rect)

        if not self.finished and self.floor_idx < F:
            i = self.floor_idx
            floor_top_y = draw_top + i * FLOOR_H
            line_y = draw_top + (i + 1) * FLOOR_H
            hp_val = max(0, int(self.floor_hp[i]))
            hp_str = format_full_words(hp_val)

            if i == F - 1:
                pct = (hp_val / self.floor_max_hp[i]) * 100.0
                pct_label = "<0.1%" if (hp_val > 0 and pct < 0.1) else f"{pct:.1f}%"
                hp_str = f"{hp_str} ({pct_label})"

            draw_active_floor_border_and_hp(target, draw_x, self.w, floor_top_y, line_y, self.accent, hp_str)

        if is_winner:
            badge_rect = pygame.Rect(draw_x + 42, draw_top + 76, self.w - 84, 166)
            glow = pygame.Surface((badge_rect.w + 48, badge_rect.h + 48), pygame.SRCALPHA)
            for exp, alpha, lw in [(16, 36, 12), (8, 76, 8), (2, 130, 5)]:
                g_rect = pygame.Rect(24 - exp, 24 - exp, badge_rect.w + exp * 2, badge_rect.h + exp * 2)
                pygame.draw.rect(glow, (*WIN_GOLD, alpha), g_rect, width=lw, border_radius=34)
            target.blit(glow, (badge_rect.x - 24, badge_rect.y - 24))

            pygame.draw.rect(target, (18, 15, 6), badge_rect, border_radius=26)
            pygame.draw.rect(target, WIN_GOLD, badge_rect, 6, border_radius=26)

            crown_cx = badge_rect.centerx
            crown_y = badge_rect.top + 38
            crown_pts = [
                (crown_cx - 40, crown_y + 20),
                (crown_cx - 48, crown_y - 6),
                (crown_cx - 19, crown_y + 6),
                (crown_cx, crown_y - 20),
                (crown_cx + 19, crown_y + 6),
                (crown_cx + 48, crown_y - 6),
                (crown_cx + 40, crown_y + 20),
            ]
            pygame.draw.polygon(target, WIN_GOLD, crown_pts)

            lbl = fit_text_surface(font_win_badge, f"{self.label_name} #1", WIN_GOLD, badge_rect.w - 30)
            target.blit(lbl, lbl.get_rect(center=(badge_rect.centerx, badge_rect.centery + 28)))

        if shaking:
            surface.blit(target, (self.x - SHAKE_PAD + ox, TOWER_TOP - SHAKE_PAD + oy))


# ----------------------------------------------------------------------------
# The planner: your blueprint as maths
#     time to break floor i  =  HP_i / (balls_i * power_i * hits_per_second_i)
# ----------------------------------------------------------------------------
_RATE_CACHE = {}


def hit_rates(F):
    """Hits per second of ONE ball on each floor, from the exact physics (floor 1: 3.75, floors 2+: 1.5)."""
    if F in _RATE_CACHE:
        return _RATE_CACHE[F]
    rates = []
    r = BALL_RADIUS
    for i in range(F):
        bottom = (i + 1) * FLOOR_H
        y, vy, hits = bottom - r, FLOOR_BOUNCE_VY, 0
        frames = 4800
        for _ in range(frames):
            vy += GRAVITY
            y += vy
            if y - r <= 0:
                y = r
                vy = abs(vy) * CEILING_RESTITUTION
            if y + r >= bottom:
                y = bottom - r
                vy = FLOOR_BOUNCE_VY
                hits += 1
        rates.append(hits / frames * FPS)
    _RATE_CACHE[F] = rates
    return rates


def _series(side, F, power_scale=1.0):
    """Ball count and power per ball for floors 0..F (F+1 numbers)."""
    n = [max(1, int(round(side["balls0"])))]
    d = [max(1e-9, float(side["power0"]) * power_scale)]
    for k in range(1, F + 1):
        n.append(max(1, int(round(min(max(side["balls_step"](n=n[-1], k=k), 1.0), 1e9)))))
        d.append(min(max(side["power_step"](q=d[-1], k=k), 1e-9), 1e30))
    return n, d


def _times(hp, n, d, rates):
    F = len(hp)
    return [hp[i] / (n[i] * d[i] * rates[i]) for i in range(F)]


def story_check(tS, tC):
    """Sprinter (fast start, slow finish) vs comeback (slow start, fast finish) race?"""
    import bisect
    F = len(tS)
    if not tS[F - 1] > 3.0 * tS[min(5, F - 1)]:
        raise ValueError("one tower must be the SPRINTER: its floors must get much slower (its power growth per floor must be smaller than the HP growth)")
    if not tC[1] > 3.0 * tC[F - 2]:
        raise ValueError("the other tower must be the COMEBACK: its floors must get much faster (its power growth per floor must be bigger than the HP growth)")
    cumS, cumC, a, b = [], [], 0.0, 0.0
    for i in range(F):
        a += tS[i]
        b += tC[i]
        cumS.append(a)
        cumC.append(b)
    best_lead = 0
    for t in sorted(set(cumS + cumC)):
        best_lead = max(best_lead, bisect.bisect_right(cumS, t + 1e-9) - bisect.bisect_right(cumC, t + 1e-9))
    if best_lead < 3:
        raise ValueError("the sprinter must lead by at least 3 floors early in the race (it leads by %d)" % best_lead)
    return best_lead


def make_plan(rc, target, margin_pct):
    """Works out HP ladder, balls and power per floor, and the planned break times.
    Like your blueprint, the tuning knob is ONLY the comeback tower's start power; the HP ladder is
    scaled once so that the winner finishes at `target` seconds."""
    F = rc["floors"]
    rates = hit_rates(F)
    hp_raw = [float(min(max(rc["hp"](i=i + 1, F=F), 1.0), 9e23)) for i in range(F)]
    if rc["hp"](i=F, F=F) > 9e23:
        raise ValueError("the hp formula grows too fast: floor %d has more than 9e23 HP (keep it under 1e21)" % F)
    sides = [rc["left"], rc["right"]]
    win = 0 if rc["winner"] == "left" else 1
    base = []
    for sd in sides:
        n_, d_ = _series(sd, F)
        base.append((n_, d_, _times(hp_raw, n_, d_, rates)))
    slow = [b[2][-1] / b[2][min(5, F - 1)] for b in base]
    spr = 0 if slow[0] >= slow[1] else 1          # sprinter = the tower that slows down more
    com = 1 - spr
    tS = base[spr][2]

    def comeback(scale):
        n_, d_ = _series(sides[com], F, scale)
        return n_, d_, _times(hp_raw, n_, d_, rates)

    def leftover(scale):
        t_c = comeback(scale)[2]
        T = {spr: sum(tS), com: sum(t_c)}
        last = {spr: tS[-1], com: t_c[-1]}
        lose = 1 - win
        return (T[lose] - T[win]) / last[lose] * 100.0

    lo, hi = math.log(1e-9), math.log(1e9)
    rising = leftover(math.exp(hi)) > leftover(math.exp(lo))
    for _ in range(100):
        mid = (lo + hi) / 2.0
        if (leftover(math.exp(mid)) < margin_pct) == rising:
            lo = mid
        else:
            hi = mid
    cscale = math.exp((lo + hi) / 2.0)
    nC, dC, tC = comeback(cscale)
    achieved = leftover(cscale)
    if abs(achieved - margin_pct) > max(1.5, margin_pct * 0.3):
        raise ValueError("these rules cannot make the %s tower win with %.0f%% HP left for the loser" % (rc["winner"], margin_pct))
    story_check(tS, tC)

    T_win = sum(tS) if win == spr else sum(tC)
    s = target / T_win                                   # scale the HP ladder so the winner finishes at `target`
    hp = [max(1, int(round(h * s))) for h in hp_raw]
    nS, dS = base[spr][0], base[spr][1]
    ns, ds = [None, None], [None, None]
    ns[spr], ns[com], ds[spr], ds[com] = nS, nC, dS, dC
    for lst in ns:
        if max(lst[:F]) > MAX_BALLS:
            raise ValueError("too many balls: %d (the limit is %d)" % (max(lst[:F]), MAX_BALLS))
    times = [_times(hp, ns[i], ds[i], rates) for i in (0, 1)]
    return {"hp": hp, "balls": ns, "power": ds, "times": times, "planned_T": [sum(times[0]), sum(times[1])],
            "cscale": cscale, "planned_margin": achieved, "hp_scale": s, "sprinter": spr}


# ----------------------------------------------------------------------------
# Sound (your glass and chime recipes, made with numpy and placed in time)
# ----------------------------------------------------------------------------
SR = 44100


class GlassAudio:
    def __init__(self, seed=1):
        self.ev = []

    def add(self, t, kind, f=1.0, vol=0.34):
        self.ev.append((t, kind, f, vol))

    @staticmethod
    def _glass(pitch, volume):
        n = int(SR * 0.22)
        t = np.arange(n) / SR
        rng = np.random.default_rng(int(pitch * 1000))
        crack = rng.uniform(-1.0, 1.0, n) * 0.55 * np.exp(-t * 62.0)
        shards = [(2400, 0.00, 34), (3750, 0.011, 40), (5100, 0.023, 44), (6800, 0.039, 50), (7900, 0.075, 54)]
        shimmer = np.zeros(n)
        for freq, delay, decay in shards:
            dt = t - delay
            m = dt >= 0
            shimmer[m] += np.sin(2.0 * np.pi * freq * pitch * dt[m]) * np.exp(-dt[m] * decay) * 0.22
        return np.tanh((crack + shimmer) * volume)

    @staticmethod
    def _chime(volume):
        n = int(SR * 1.15)
        t = np.arange(n) / SR
        sig = np.zeros(n)
        for freq, delay in [(523.25, 0.00), (659.25, 0.09), (783.99, 0.18), (1046.50, 0.27)]:
            dt = t - delay
            m = dt >= 0
            env = np.exp(-dt[m] * 4.2) * (1.0 - np.exp(-dt[m] * 95.0))
            sig[m] += (np.sin(2.0 * np.pi * freq * dt[m]) + 0.35 * np.sin(4.0 * np.pi * freq * dt[m])) * env * 0.35
        return np.tanh(sig * volume)

    def save(self, path, duration):
        buf = np.zeros(int((duration + 1.5) * SR))
        for t, kind, f, vol in self.ev:
            s = self._glass(f, vol) if kind == "glass" else self._chime(vol)
            a = int(t * SR)
            if 0 <= a < len(buf):
                s = s[: len(buf) - a]
                buf[a:a + len(s)] += s
        peak = np.abs(buf).max()
        if peak > 0:
            buf *= 0.85 / peak
        data = (buf * 32767).astype(np.int16)
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes(data.tobytes())


# ----------------------------------------------------------------------------
# The race
# ----------------------------------------------------------------------------
def _tobytes(surface):
    fn = getattr(pygame.image, "tobytes", None) or pygame.image.tostring
    return fn(surface, "RGB")


def verification_table(rc, left, right, winner):
    print("\n================ REAL MATH BREAK LOG ================")
    print("Floor | HP               | %-10s | %-12s" % (left.label_name, right.label_name))
    print("-" * 56)
    for i in range(left.F):
        lt = f"{left.break_times[i]:6.2f}s" if i < len(left.break_times) else "   --- "
        rt = f"{right.break_times[i]:6.2f}s" if i < len(right.break_times) else "   --- "
        print(f"F{i + 1:02d}   | {format_full_words(left.floor_max_hp[i]):<16} | {lt:>10} | {rt:>12}")
    loser = right if winner is left else left
    if not loser.finished and loser.floor_idx < loser.F:
        rem = max(0, loser.floor_hp[loser.floor_idx])
        print("WINNER %s at %.2fs | %s on floor %d with %s HP left (%.2f%%)" % (
            winner.label_name, winner.finish_time, loser.label_name, loser.floor_idx + 1,
            format_full_words(rem), rem / loser.floor_max_hp[loser.floor_idx] * 100.0))
    print("Total hits - %s: %s | %s: %s\n" % (left.label_name, f"{left.total_hits:,}", right.label_name, f"{right.total_hits:,}"))


class NeonSim:
    OUT_W, OUT_H, OUT_FPS = OUT_W, OUT_H, OUT_FPS
    CRF = 23
    MAXRATE = "10M"

    @staticmethod
    def make_audio(rc):
        return GlassAudio(rc["seed"])

    @classmethod
    def prepare(cls, rc):
        """Plans the race with the maths, then test-runs it with the real physics (no pictures).
        The real physics is a little slower than the ideal maths on the fast final floors, so the
        measured difference is fed back into the plan until the loser has 5-10% HP left."""
        want_len = float(os.environ.get("TARGET_SECONDS") or rc["seconds"])
        want_len = max(35.0, min(58.0, want_len))
        want_margin = float(rc["margin"])
        base_seed = rc["seed"]
        plan_len, plan_margin = want_len, want_margin
        lags, best = [], None
        t0 = time.time()
        if not os.environ.get("ALLOW_SPRINTER_WIN"):
            # Your blueprint: the COMEBACK tower overtakes at the end and wins by inches. (A sprinter win would
            # have to be decided inside a ~1 second final floor, too small for the physics noise.)
            rc["seed"] = base_seed
            probe = make_plan(rc, want_len, want_margin)
            comeback = 1 - probe["sprinter"]
            want_side = "left" if comeback == 0 else "right"
            if rc["winner"] != want_side:
                print("The %s tower is the COMEBACK tower, so it wins (as in your blueprint)." % want_side)
                rc["winner"] = want_side
        for attempt in range(1, 41):
            rc["seed"] = base_seed + attempt * 17
            try:
                rc["plan"] = make_plan(rc, plan_len, plan_margin)
            except ValueError:
                if attempt == 1:
                    raise
                plan_margin = (plan_margin + want_margin) / 2.0     # the correction was too big: go half way back
                continue
            info = cls(rc, draw=False, stop_at_win=True).run()
            side_ok = info["winner_side"] == rc["winner"]
            pct = info["leftover"]
            len_ok = abs(info["duration"] - want_len) <= 0.06 * want_len
            win_idx = 0 if rc["winner"] == "left" else 1
            sprinter_wins = (rc["plan"]["sprinter"] == win_idx)     # then the loser's last floor is very short
            lo_ok, hi_ok = (2.0, 13.0) if sprinter_wins else (3.5, 12.0)
            marg_ok = lo_ok <= pct <= hi_ok
            lose = 1 if info["winner_side"] == "left" else 0
            t_l = rc["plan"]["times"][lose]
            j, f_rem = info["loser_progress"]
            tau = sum(t_l[:j]) + (1.0 - f_rem) * t_l[j]            # when the plan said the loser reaches this point
            lag = info["duration"] - tau                          # >0: the real physics is slower than the plan
            print("Test run %2d: %s won at %.1fs | loser has %s HP left (wanted %.0f%%) | physics lag %+.2fs" % (
                attempt, info["winner_side"], info["duration"], ("%.1f%%" % pct) if pct <= 100 else "more than a floor", want_margin, lag))
            score = (0 if side_ok else 1, abs(min(pct, 300.0) - want_margin), abs(info["duration"] - want_len))
            if best is None or score < best[0]:
                best = (score, rc["plan"], dict(info), rc["seed"])
            if side_ok and len_ok and marg_ok:
                return info
            if time.time() - t0 > 100 and best[0][0] == 0:
                break
            lags = (lags + [lag])[-4:]
            plan_margin = max(-3000.0, min(100.0, want_margin - (sum(lags) / len(lags)) / t_l[-1] * 100.0))
            plan_len = max(30.0, min(60.0, plan_len * want_len / max(info["duration"], 1.0)))
        if best[0][0] == 0:
            rc["plan"], rc["seed"] = best[1], best[3]
            print("Using the closest test run (loser has %.1f%% left)." % min(best[2]["leftover"], 999))
            return best[2]
        raise RuntimeError("could not make the %s tower win with the real physics" % rc["winner"])

    def __init__(self, rc, draw, writer=None, audio=None, stop_at_win=False):
        self.rc, self.draw, self.writer, self.audio, self.stop_at_win = rc, draw, writer, audio, stop_at_win
        plan = rc["plan"]
        seed = rc["seed"]
        rng = random.Random(seed)                 # physics random numbers (same in test run and final video)
        vrng = random.Random(seed + 7919)         # picture-only random numbers (shake)
        L, R = rc["left"], rc["right"]
        grid_col = tuple(rc.get("grid") or GRID_LINE_COLOR)
        self.left = Tower(LEFT_TOWER_X, L["name"], L["color"], L["rule"], plan["hp"], plan["balls"][0], plan["power"][0], rng, vrng, grid_color=grid_col)
        self.right = Tower(RIGHT_TOWER_X, R["name"], R["color"], R["rule"], plan["hp"], plan["balls"][1], plan["power"][1], rng, vrng, grid_color=grid_col)
        self.F = len(plan["hp"])
        if draw:
            init_fonts()
            self.canvas = pygame.Surface((RENDER_W, RENDER_H))
            bg_pair = rc.get("bg") or [BG_COLOR, BG_COLOR]
            self.bg_surf = _make_bg_surface(bg_pair, rc.get("bg_style", "clean"), seed, grid_col)

    # -- drawing ----------------------------------------------------------
    def _header_footer(self, display_time, winner):
        surface, rc = self.canvas, self.rc
        draw_d_physics_logo(surface, RENDER_W // 2, int(RENDER_H * 0.102), scale=LOGO_SCALE, time_sec=display_time)

        title = fit_text_surface(font_title, rc["title"], TEXT_WHITE, RENDER_W - 100)
        surface.blit(title, title.get_rect(center=(RENDER_W // 2, 408)))

        sub = fit_text_surface(font_sub, "%d FLOORS \u2014 100%% REAL MATH PHYSICS" % self.F, TEXT_MUTED, RENDER_W - 100)
        surface.blit(sub, sub.get_rect(center=(RENDER_W // 2, 472)))

        if winner is not None:
            cg = font_congrats.render("CONGRATULATIONS!", True, WIN_GOLD)
            surface.blit(cg, cg.get_rect(center=(RENDER_W // 2, 2236)))
            w_text = "%s (%s) WINS!" % (winner.label_name, winner.short)
            q = fit_text_surface(font_bottom_q, w_text, WIN_GOLD, RENDER_W - 100)
            surface.blit(q, q.get_rect(center=(RENDER_W // 2, 2318)))
        else:
            q = fit_text_surface(font_bottom_q, "%s OR %s?" % (self.left.label_name, self.right.label_name), TEXT_WHITE, RENDER_W - 100)
            surface.blit(q, q.get_rect(center=(RENDER_W // 2, 2292)))

        tm = font_timer_val.render(f"{display_time:05.2f}s", True, TEXT_MUTED)
        surface.blit(tm, tm.get_rect(center=(RENDER_W // 2, 2440)))

    def _render(self, elapsed, winner, t_win):
        self.canvas.blit(self.bg_surf, (0, 0))
        display_time = t_win if winner is not None else elapsed
        self._header_footer(display_time, winner)
        self.left.draw(self.canvas, is_winner=(winner is self.left))
        self.right.draw(self.canvas, is_winner=(winner is self.right))
        draw_hook_banner(self.canvas, elapsed, self.rc["hook"], self.left.accent, self.right.accent)
        out = self.canvas
        if (OUT_W, OUT_H) != (RENDER_W, RENDER_H):
            out = pygame.transform.smoothscale(self.canvas, (OUT_W, OUT_H))
        return _tobytes(out)

    # -- run --------------------------------------------------------------
    def run(self):
        dt = 1.0 / FPS
        step = max(1, FPS // OUT_FPS)
        winner, t_win = None, None
        logged = [0, 0]
        frame = 0
        while True:
            elapsed = frame / float(FPS)
            self.left.update(dt, elapsed)
            self.right.update(dt, elapsed)

            if self.audio:
                for n, tw in enumerate((self.left, self.right)):
                    while logged[n] < len(tw.break_times):
                        idx = logged[n]
                        self.audio.add(tw.break_times[idx], "glass", 0.88 + idx * 0.017, 0.34)
                        logged[n] += 1

            if winner is None:
                done = [t for t in (self.left, self.right) if t.finished]
                if done:
                    winner = min(done, key=lambda t: t.finish_time)
                    t_win = winner.finish_time
                    if self.audio:
                        self.audio.add(t_win, "chime", 1.0, 0.28)
                    if self.stop_at_win:
                        break
                    verification_table(self.rc, self.left, self.right, winner)

            if self.draw and frame % step == 0:
                self.writer.write_raw(self._render(elapsed, winner, t_win))

            frame += 1
            if winner is not None and elapsed >= t_win + ENDING_SECONDS:
                break
            if elapsed > 150:
                raise RuntimeError("the race did not finish")

        loser = self.right if winner is self.left else self.left
        if loser.finished:
            leftover = 0.0
        elif loser.floor_idx < loser.F - 1:
            leftover = 100.0 + 100.0 * (loser.F - 1 - loser.floor_idx)
        else:
            leftover = loser.floor_hp[loser.F - 1] / loser.floor_max_hp[loser.F - 1] * 100.0
        j = min(loser.floor_idx, loser.F - 1)
        f_rem = 0.0 if loser.finished else loser.floor_hp[j] / loser.floor_max_hp[j]
        return {"duration": t_win, "total": elapsed, "ended": True, "winner": winner.label_name,
                "winner_side": "left" if winner is self.left else "right", "leftover": leftover,
                "loser_progress": (j, f_rem)}