"""
neon_tower.py - your "D PHYSICS" neon tower race, running without a window.

This is your own tower code (same look, same logo, same physics, same glass sound),
changed in only 3 ways so a robot can run it every day:
  1. No window and no screen recording: every frame goes straight into FFmpeg.
  2. Colors, names, floor strength (HP) and the power rule of each tower come from a
     daily "recipe" (written by Gemini) instead of being fixed numbers.
  3. How long each floor takes is CALCULATED from the maths (floor HP divided by tower
     power), so the winner comes from the formulas. The recipe says who should win.

daily.py imports this file by itself. You do not run it directly.
"""
import math
import os
import random
import wave

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import numpy as np
import pygame

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
RENDER_W, RENDER_H = 1440, 2560      # drawing size (9:16), same as your code
PHYS_FPS = 60                        # physics always runs at 60 like your code
ENDING_SECONDS = 4.0                 # how long the winner screen stays
MIN_FLOOR_SEC = 0.30                 # fastest a floor may break


def _env_size():
    try:
        w, h = (os.environ.get("NEON_OUT") or "1440x2560").lower().split("x")
        return int(w), int(h)
    except Exception:
        return 1440, 2560


OUT_W, OUT_H = _env_size()           # video size. Change with the NEON_OUT variable, e.g. 1080x1920
OUT_FPS = 30 if (os.environ.get("NEON_FPS") or "60") == "30" else 60

BG_COLOR = (4, 4, 10)
GRID_LINE_COLOR = (46, 52, 74)
TEXT_WHITE = (248, 250, 255)
TEXT_INACTIVE = (182, 190, 212)
TEXT_MUTED = (180, 188, 210)
WIN_GOLD = (255, 220, 75)

TOWER_W = 570
TOWER_TOP = 720
TOWER_H_TARGET = 1426                # tower height stays the same whatever the floor count
LEFT_TOWER_X = 105
RIGHT_TOWER_X = RENDER_W - 105 - TOWER_W
LOGO_SCALE = RENDER_W / 1080.0

# ----------------------------------------------------------------------------
# Fonts (works on Windows, Mac and the Linux robot)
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


def init_fonts(floor_h):
    global font_logo, font_title, font_sub, font_stat_main, font_stat_sub
    global font_floor_inactive, font_floor_active, font_congrats, font_bottom_q, font_timer_val, font_win_badge
    pygame.font.init()
    k = max(1.0, min(1.5, floor_h / 62.0))
    font_logo = _font("mono", 56 * LOGO_SCALE)
    font_title = _font("bold", 52)
    font_sub = _font("bold", 32)
    font_stat_main = _font("bold", 35)
    font_stat_sub = _font("bold", 25)
    font_floor_inactive = _font("bold", 21 * k)
    font_floor_active = _font("bold", 38)
    font_congrats = _font("bold", 38)
    font_bottom_q = _font("bold", 48)
    font_timer_val = _font("bold", 42)
    font_win_badge = _font("bold", 44)


# Caches so drawing stays fast
_BALL_CACHE = {}
_BORDER_CACHE = {}
_UNDER_GLOW_CACHE = {}
_ACTIVE_BARRIER_CACHE = {}
_LOGO_BG_CACHE = {}
_LABEL_CACHE = {}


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


def get_neon_ball_sprite(color, radius):
    key = (color, radius)
    if key in _BALL_CACHE:
        return _BALL_CACHE[key]

    halo_r = int(radius * 3.0)
    size = halo_r * 2 + 4
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    c = (size // 2, size // 2)

    glow_layers = [
        (radius * 2.8, 14),
        (radius * 2.2, 28),
        (radius * 1.75, 52),
        (radius * 1.38, 95),
        (radius * 1.14, 155),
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
    glow_h = 26
    key = (w, color)
    if key not in _UNDER_GLOW_CACHE:
        strip = pygame.Surface((w - 8, glow_h), pygame.SRCALPHA)
        for row in range(glow_h):
            t = (row + 1) / glow_h
            alpha = int(52 * (t ** 2))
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

        for lw, alpha in [(16, 36), (10, 82), (6, 175)]:
            pygame.draw.line(fx_surf, (*color, alpha), (local_left, local_top), (local_left, local_bot), lw)
            pygame.draw.line(fx_surf, (*color, alpha), (local_right, local_top), (local_right, local_bot), lw)

        for h_bar, alpha, rad in [(24, 42, 12), (16, 88, 8), (10, 210, 5)]:
            bar_rect = pygame.Rect(local_left - 4, local_bot - h_bar // 2, w + 8, h_bar)
            pygame.draw.rect(fx_surf, (*color, alpha), bar_rect, border_radius=rad)

        core_rect = pygame.Rect(local_left - 2, local_bot - 2, w + 4, 4)
        pygame.draw.rect(fx_surf, (255, 255, 255, 245), core_rect, border_radius=2)
        _ACTIVE_BARRIER_CACHE[barrier_key] = fx_surf

    surface.blit(_ACTIVE_BARRIER_CACHE[barrier_key], (x - pad, floor_top_y - pad))

    t_surf = font_floor_active.render(hp_str, True, TEXT_WHITE)
    max_label_w = w - 48
    if t_surf.get_width() > max_label_w:
        scale_f = max_label_w / t_surf.get_width()
        t_surf = pygame.transform.smoothscale(
            t_surf, (int(t_surf.get_width() * scale_f), int(t_surf.get_height() * scale_f))
        )

    t_rect = t_surf.get_rect(center=(cx, line_y))
    pill_rect = t_rect.inflate(36, 14)

    pill_glow = pygame.Surface((pill_rect.w + 26, pill_rect.h + 26), pygame.SRCALPHA)
    for exp, alpha, lw in [(8, 45, 6), (4, 95, 4)]:
        pg_rect = pygame.Rect(13 - exp, 13 - exp, pill_rect.w + exp * 2, pill_rect.h + exp * 2)
        pygame.draw.rect(pill_glow, (*color, alpha), pg_rect, width=lw, border_radius=18)
    surface.blit(pill_glow, (pill_rect.x - 13, pill_rect.y - 13))

    pygame.draw.rect(surface, (6, 8, 16), pill_rect, border_radius=14)
    pygame.draw.rect(surface, color, pill_rect, width=4, border_radius=14)
    shadow_surf = font_floor_active.render(hp_str, True, (0, 0, 0))
    if shadow_surf.get_size() != t_surf.get_size():
        shadow_surf = pygame.transform.smoothscale(shadow_surf, t_surf.get_size())
    surface.blit(shadow_surf, (t_rect.x + 2, t_rect.y + 2))
    surface.blit(t_surf, t_rect)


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


def _inactive_label(hp_str, max_w):
    key = (hp_str, max_w)
    if key not in _LABEL_CACHE:
        t_surf = font_floor_inactive.render(hp_str, True, TEXT_INACTIVE)
        if t_surf.get_width() > max_w:
            scale_f = max_w / t_surf.get_width()
            t_surf = pygame.transform.smoothscale(
                t_surf, (int(t_surf.get_width() * scale_f), int(t_surf.get_height() * scale_f))
            )
        _LABEL_CACHE[key] = t_surf
    return _LABEL_CACHE[key]


# ----------------------------------------------------------------------------
# Physics (your code, with a seeded random generator so every run is repeatable)
# ----------------------------------------------------------------------------
class PhysicsBall:
    def __init__(self, x, y, vx, vy, color, radius, rng):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.color = color
        self.radius = radius
        self.rng = rng

    def update(self, left_x, right_x, top_y, bottom_y):
        self.vy += 0.45
        self.x += self.vx
        self.y += self.vy

        hit_floor = False

        if self.x - self.radius <= left_x:
            self.x = left_x + self.radius
            self.vx = abs(self.vx) * 0.94
        elif self.x + self.radius >= right_x:
            self.x = right_x - self.radius
            self.vx = -abs(self.vx) * 0.94

        if self.y - self.radius <= top_y:
            self.y = top_y + self.radius
            self.vy = abs(self.vy) * 0.92

        if self.y + self.radius >= bottom_y:
            self.y = bottom_y - self.radius
            self.vy = -10.4
            self.vx += self.rng.uniform(-1.3, 1.3)
            self.vx = max(-13.5, min(13.5, self.vx))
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

    def draw(self, surface):
        sprite = get_neon_ball_sprite(self.color, self.radius)
        surface.blit(sprite, sprite.get_rect(center=(int(self.x), int(self.y))))


class Tower:
    def __init__(self, x, name, accent, rule_label, powers, hp_list, durations, ball_count, radius, rng, floor_h):
        self.x = x
        self.w = TOWER_W
        self.label_name = name
        self.rule_label = rule_label
        self.accent = accent
        self.ball_radius = radius
        self.rng = rng
        self.floor_h = floor_h
        self.F = len(hp_list)
        self.tower_h = floor_h * self.F
        self.floor_durations = durations
        self.powers = powers                      # power before each floor (and after the last one)

        self.floor_idx = 0
        self.floor_max_hp = list(hp_list)
        self.floor_hp = list(hp_list)
        self.finished = False
        self.finish_time = None
        self.flash_timer = 0.0
        self.break_log = []                       # (time, floor number) used for the glass sound

        self.ball_count = ball_count
        self.total_power = powers[0]

        self.balls = []
        self._spawn_balls()

    def _spawn_balls(self):
        self.balls = []
        chamber_top = TOWER_TOP
        chamber_bottom = TOWER_TOP + self.floor_h
        r = self.ball_radius
        for _ in range(self.ball_count):
            bx = self.rng.uniform(self.x + r + 6, self.x + self.w - r - 6)
            by = self.rng.uniform(chamber_top + r + 4, chamber_bottom - r - 4)
            vx = self.rng.uniform(-7.5, 7.5)
            vy = self.rng.uniform(-4.0, 3.5)
            self.balls.append(PhysicsBall(bx, by, vx, vy, self.accent, r, self.rng))

    def _expected_hits_per_second(self, chamber_height):
        g = 0.45
        v0 = 10.4
        travel = max(14.0, chamber_height - self.ball_radius * 2.0)
        apex = (v0 * v0) / (2.0 * g)
        if travel >= apex:
            period_frames = (2.0 * v0) / g
        else:
            v_top = math.sqrt(max(0.0, v0 * v0 - 2.0 * g * travel))
            t_up = (v0 - v_top) / g
            v_down = v_top * 0.92
            v_bot = math.sqrt(v_down * v_down + 2.0 * g * travel)
            t_down = (v_bot - v_down) / g
            period_frames = max(4.0, t_up + t_down)
        hits_per_ball = PHYS_FPS / period_frames
        return max(1.0, len(self.balls) * hits_per_ball)

    def _header_lines(self):
        line1 = f"{self.ball_count} Balls ({format_full_words(self.total_power)})"
        line2 = f"{self.rule_label} Each Floor | Floor {self.floor_idx}/{self.F}"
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

        chamber_top = TOWER_TOP
        if self.finished:
            chamber_bottom = TOWER_TOP + self.tower_h
            for b in self.balls:
                b.update(self.x, self.x + self.w, chamber_top, chamber_bottom)
            self._resolve_collisions_fast()
            return

        chamber_bottom = TOWER_TOP + (self.floor_idx + 1) * self.floor_h
        chamber_h = chamber_bottom - chamber_top

        floor_hits = 0
        for b in self.balls:
            if b.update(self.x, self.x + self.w, chamber_top, chamber_bottom):
                floor_hits += 1

        self._resolve_collisions_fast()

        if floor_hits > 0:
            target_dur = self.floor_durations[self.floor_idx]
            max_hp = self.floor_max_hp[self.floor_idx]
            expected_total_hits = max(1.0, self._expected_hits_per_second(chamber_h) * target_dur)
            damage_per_hit = max_hp / expected_total_hits

            self.floor_hp[self.floor_idx] -= floor_hits * damage_per_hit

            if self.floor_hp[self.floor_idx] <= 0:
                self.floor_hp[self.floor_idx] = 0
                broken_idx = self.floor_idx
                self.floor_idx += 1
                self.total_power = self.powers[min(self.floor_idx, len(self.powers) - 1)]
                self.flash_timer = 0.14
                self.break_log.append((elapsed_time, broken_idx))

                if self.floor_idx >= self.F:
                    self.finished = True
                    self.finish_time = elapsed_time

    def draw(self, surface, is_winner=False):
        cx = self.x + self.w // 2
        F = self.F
        line1, line2 = self._header_lines()

        s1 = font_stat_main.render(line1, True, self.accent)
        if s1.get_width() > self.w + 48:
            scale_f = (self.w + 48) / s1.get_width()
            s1 = pygame.transform.smoothscale(
                s1, (int(s1.get_width() * scale_f), int(s1.get_height() * scale_f))
            )
        surface.blit(s1, s1.get_rect(center=(cx, 602)))

        s2 = font_stat_sub.render(line2, True, self.accent)
        if s2.get_width() > self.w + 56:
            scale_f = (self.w + 56) / s2.get_width()
            s2 = pygame.transform.smoothscale(
                s2, (int(s2.get_width() * scale_f), int(s2.get_height() * scale_f))
            )
        surface.blit(s2, s2.get_rect(center=(cx, 662)))

        tower_rect = pygame.Rect(self.x, TOWER_TOP, self.w, self.tower_h)
        pygame.draw.rect(surface, BG_COLOR, tower_rect)

        if self.flash_timer > 0 and not self.finished:
            fy = TOWER_TOP + self.floor_idx * self.floor_h
            flash_surf = pygame.Surface((self.w, self.floor_h), pygame.SRCALPHA)
            flash_surf.fill((*self.accent, 65))
            surface.blit(flash_surf, (self.x, fy))

        border_col = WIN_GOLD if is_winner else self.accent
        draw_neon_rect_border(surface, tower_rect, border_col, main_width=(8 if is_winner else 4))

        if not self.finished and self.floor_idx < F:
            active_line_y = TOWER_TOP + (self.floor_idx + 1) * self.floor_h
            draw_active_floor_under_glow(surface, self.x, self.w, active_line_y, self.accent)

        for b in self.balls:
            b.draw(surface)

        for i in range(self.floor_idx + 1, F):
            line_y = TOWER_TOP + (i + 1) * self.floor_h
            hp_str = format_full_words(self.floor_max_hp[i])
            t_surf = _inactive_label(hp_str, self.w - 92)
            t_rect = t_surf.get_rect(center=(cx, line_y))
            cutout_rect = pygame.Rect(
                t_rect.left - 10, t_rect.top - 2,
                t_rect.width + 20, t_rect.height + 4
            )

            if i < F - 1:
                pygame.draw.line(
                    surface, GRID_LINE_COLOR,
                    (self.x + 4, line_y), (self.x + self.w - 4, line_y), 2
                )

            pygame.draw.rect(surface, BG_COLOR, cutout_rect)
            surface.blit(t_surf, t_rect)

        if not self.finished and self.floor_idx < F:
            i = self.floor_idx
            floor_top_y = TOWER_TOP + i * self.floor_h
            line_y = TOWER_TOP + (i + 1) * self.floor_h
            hp_val = max(0, math.ceil(self.floor_hp[i]))
            hp_str = format_full_words(hp_val)

            if i == F - 1:
                pct = (hp_val / self.floor_max_hp[i]) * 100.0
                hp_str = f"{hp_str} ({pct:.1f}%)"

            draw_active_floor_border_and_hp(
                surface, self.x, self.w, floor_top_y, line_y, self.accent, hp_str
            )

        if is_winner:
            badge_rect = pygame.Rect(self.x + 45, TOWER_TOP + 70, self.w - 90, 160)
            glow = pygame.Surface((badge_rect.w + 48, badge_rect.h + 48), pygame.SRCALPHA)
            pygame.draw.rect(glow, (*WIN_GOLD, 100), (0, 0, glow.get_width(), glow.get_height()), border_radius=38)
            surface.blit(glow, (badge_rect.x - 24, badge_rect.y - 24))

            pygame.draw.rect(surface, (16, 14, 8), badge_rect, border_radius=26)
            pygame.draw.rect(surface, WIN_GOLD, badge_rect, 6, border_radius=26)

            crown_cx = badge_rect.centerx
            crown_y = badge_rect.top + 36
            crown_pts = [
                (crown_cx - 38, crown_y + 18),
                (crown_cx - 46, crown_y - 6),
                (crown_cx - 18, crown_y + 5),
                (crown_cx, crown_y - 18),
                (crown_cx + 18, crown_y + 5),
                (crown_cx + 46, crown_y - 6),
                (crown_cx + 38, crown_y + 18),
            ]
            pygame.draw.polygon(surface, WIN_GOLD, crown_pts)

            lbl = font_win_badge.render(f"{self.label_name} #1", True, WIN_GOLD)
            surface.blit(lbl, lbl.get_rect(center=(badge_rect.centerx, badge_rect.centery + 26)))


# ----------------------------------------------------------------------------
# The maths: how long does every floor take?  time = floor HP / tower power
# ----------------------------------------------------------------------------
def make_plan(rc, target, closeness):
    """Works out floor HP, power of each tower on each floor, and how long each floor takes.
    The tower named in rc['winner'] finishes at `target` seconds; the other one finishes
    about (1 + closeness) times later. To get that, the winner's START power is scaled
    (the new number is shown on screen, so the video always matches the maths)."""
    F = rc["floors"]
    win = 0 if rc["winner"] == "left" else 1
    sides = [rc["left"], rc["right"]]
    hp = [float(min(max(rc["hp"](i=i + 1, F=F), 50.0), 9e23)) for i in range(F)]

    def powers(side, scale):
        p = [max(1.0, side["power0"] * scale)]
        for k in range(1, F + 1):
            p.append(min(max(side["step"](p=p[-1], k=k), 1.0), 1e30))
        return p

    def times(pw, v):
        return [max(MIN_FLOOR_SEC, hp[i] / (pw[i] * v)) for i in range(F)]

    def solve_v(pw):
        lo, hi = -60.0, 60.0                      # log10 of the speed constant
        for _ in range(100):
            mid = (lo + hi) / 2.0
            if sum(times(pw, 10.0 ** mid)) > target:
                lo = mid
            else:
                hi = mid
        return 10.0 ** ((lo + hi) / 2.0)

    # Fine-tune the START power of the tower that has the bigger start number (a small change on a
    # big number is not noticeable). Making the winner stronger or the loser weaker both work.
    tune = 0 if sides[0]["power0"] >= sides[1]["power0"] else 1
    want = 1.0 + closeness

    def tidy(p0):
        return float("%.3g" % p0) if p0 >= 1000 else float(max(1, round(p0)))

    def build(scale):
        pw = [None, None]
        for n in (0, 1):
            s_ = sides[n]
            if n == tune:
                s_ = dict(s_, power0=tidy(s_["power0"] * scale))
            pw[n] = powers(s_, 1.0)
        v = solve_v(pw[win])
        return pw, v, sum(times(pw[1 - win], v)) / target

    lo, hi = -40.0, 40.0                          # ln of the scale
    rising = (tune == win)                        # stronger winner -> bigger ratio
    for _ in range(80):
        mid = (lo + hi) / 2.0
        r = build(math.exp(mid))[2]
        if (r < want) == rising:
            lo = mid
        else:
            hi = mid
    pw, v, ratio = build(math.exp((lo + hi) / 2.0))
    p_win, p_lose = pw[win], pw[1 - win]
    t_win = times(p_win, v)
    t_lose = times(p_lose, v)
    ratio = sum(t_lose) / max(sum(t_win), 1e-9)
    if abs(ratio - want) > 0.04:
        raise ValueError("these formulas cannot make the %s tower win by %.0f%%" % (rc["winner"], closeness * 100))
    pw = [None, None]
    pw[win], pw[1 - win] = p_win, p_lose
    du = [None, None]
    du[win], du[1 - win] = t_win, t_lose
    return {"hp": hp, "powers": pw, "durs": du, "planned_winner": sum(t_win), "planned_loser": sum(t_lose)}


# ----------------------------------------------------------------------------
# Glass-shatter sound (your recipe, made with numpy and placed in time)
# ----------------------------------------------------------------------------
SR = 44100


class GlassAudio:
    def __init__(self, seed=1):
        self.ev = []

    def add(self, t, kind, f=1.0, vol=0.34):
        self.ev.append((t, f, vol))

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

    def save(self, path, duration):
        buf = np.zeros(int((duration + 1.0) * SR))
        for t, pitch, vol in self.ev:
            s = self._glass(pitch, vol)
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


class NeonSim:
    OUT_W, OUT_H, OUT_FPS = OUT_W, OUT_H, OUT_FPS
    CRF = 23
    MAXRATE = "10M"

    @staticmethod
    def make_audio(rc):
        return GlassAudio(rc["seed"])

    @classmethod
    def prepare(cls, rc):
        """Plans the race and does a quick test run (no pictures) to check that the right tower
        wins and the length is right. Fixes the plan if not. Returns the test-run result."""
        want_len = float(os.environ.get("TARGET_SECONDS") or rc["seconds"])
        want_len = max(25.0, min(52.0, want_len))
        plan_len, closeness = want_len, float(rc["closeness"])
        info = None
        for attempt in range(1, 5):
            rc["plan"] = make_plan(rc, plan_len, closeness)
            info = cls(rc, draw=False).run()
            ok_winner = info["winner_side"] == rc["winner"]
            actual = info["duration"]
            print("Test run %d: %s tower won at %.1fs (planned %.1fs, wanted %s)" % (
                attempt, info["winner_side"], actual, plan_len, rc["winner"]))
            if ok_winner and abs(actual - want_len) <= 0.07 * want_len:
                return info
            if not ok_winner:
                closeness = min(0.25, closeness + 0.04)
            plan_len = max(25.0, min(55.0, plan_len * want_len / max(actual, 1.0)))
        if info["winner_side"] != rc["winner"]:
            raise RuntimeError("could not make the %s tower win" % rc["winner"])
        return info

    def __init__(self, rc, draw, writer=None, audio=None):
        self.rc, self.draw, self.writer, self.audio = rc, draw, writer, audio
        plan = rc["plan"]
        F = rc["floors"]
        floor_h = TOWER_H_TARGET // F
        rng = random.Random(rc["seed"])
        L, R = rc["left"], rc["right"]
        self.left = Tower(LEFT_TOWER_X, L["name"], L["color"], L["label"], plan["powers"][0], plan["hp"],
                          plan["durs"][0], rc["balls"], rc["radius"], rng, floor_h)
        self.right = Tower(RIGHT_TOWER_X, R["name"], R["color"], R["label"], plan["powers"][1], plan["hp"],
                           plan["durs"][1], rc["balls"], rc["radius"], rng, floor_h)
        self.F = F
        if draw:
            pygame.font.init()
            init_fonts(floor_h)
            self.canvas = pygame.Surface((RENDER_W, RENDER_H))

    # -- drawing ----------------------------------------------------------
    def _header_footer(self, elapsed, winner):
        surface, rc = self.canvas, self.rc
        draw_d_physics_logo(surface, RENDER_W // 2, int(RENDER_H * 0.115), scale=LOGO_SCALE, time_sec=elapsed)

        title = font_title.render(rc["title"], True, TEXT_WHITE)
        if title.get_width() > RENDER_W - 120:
            f = (RENDER_W - 120) / title.get_width()
            title = pygame.transform.smoothscale(title, (int(title.get_width() * f), int(title.get_height() * f)))
        surface.blit(title, title.get_rect(center=(RENDER_W // 2, 428)))

        sub = font_sub.render("%d FLOORS — %d NEON BALLS EACH SIDE" % (self.F, rc["balls"]), True, TEXT_MUTED)
        surface.blit(sub, sub.get_rect(center=(RENDER_W // 2, 502)))

        if winner is not None:
            cg = font_congrats.render("CONGRATULATIONS!", True, WIN_GOLD)
            surface.blit(cg, cg.get_rect(center=(RENDER_W // 2, 2228)))
            w_text = "%s (%s) WINS!" % (winner.label_name, winner.rule_label.upper())
            q = font_bottom_q.render(w_text, True, winner.accent)
            if q.get_width() > RENDER_W - 100:
                f = (RENDER_W - 100) / q.get_width()
                q = pygame.transform.smoothscale(q, (int(q.get_width() * f), int(q.get_height() * f)))
            surface.blit(q, q.get_rect(center=(RENDER_W // 2, 2314)))
        else:
            q = font_bottom_q.render("%s OR %s?" % (self.left.label_name, self.right.label_name), True, self.left.accent)
            surface.blit(q, q.get_rect(center=(RENDER_W // 2, 2298)))

        tm = font_timer_val.render(f"{elapsed:05.2f}s", True, TEXT_MUTED)
        surface.blit(tm, tm.get_rect(center=(RENDER_W // 2, 2442)))

    def _render(self, elapsed, winner):
        self.canvas.fill(BG_COLOR)
        self._header_footer(elapsed, winner)
        self.left.draw(self.canvas, is_winner=(winner is self.left))
        self.right.draw(self.canvas, is_winner=(winner is self.right))
        out = self.canvas
        if (OUT_W, OUT_H) != (RENDER_W, RENDER_H):
            out = pygame.transform.smoothscale(self.canvas, (OUT_W, OUT_H))
        return _tobytes(out)

    # -- run --------------------------------------------------------------
    def run(self):
        dt = 1.0 / PHYS_FPS
        step = max(1, PHYS_FPS // OUT_FPS)
        winner, t_win = None, None
        logged = [0, 0]
        frame = 0
        while True:
            elapsed = frame / float(PHYS_FPS)
            self.left.update(dt, elapsed)
            self.right.update(dt, elapsed)

            if self.audio:
                for n, tw in enumerate((self.left, self.right)):
                    while logged[n] < len(tw.break_log):
                        t, idx = tw.break_log[logged[n]]
                        logged[n] += 1
                        self.audio.add(t, "glass", 0.88 + 0.33 * idx / max(1, self.F - 1), 0.34)

            if winner is None:
                done = [t for t in (self.left, self.right) if t.finished]
                if done:
                    winner = min(done, key=lambda t: t.finish_time)
                    t_win = elapsed

            if self.draw and frame % step == 0:
                self.writer.write_raw(self._render(elapsed, winner))

            frame += 1
            if winner is not None and elapsed >= t_win + ENDING_SECONDS:
                break
            if elapsed > 150:
                raise RuntimeError("the race did not finish")
        return {"duration": t_win, "total": elapsed, "ended": True,
                "winner": winner.label_name, "winner_side": "left" if winner is self.left else "right"}
