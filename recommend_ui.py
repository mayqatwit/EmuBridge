"""The "For You" tab: a controller-friendly grid of recommended games."""
from __future__ import annotations

import webbrowser
from typing import Dict, Optional

import pygame

import recommender
from input_system import Action, InputManager
from ui_grid import draw_glow, draw_shadow, vgradient


class RecommendPanel:
    """Drawn inside the library screen when the "For You" tab is selected.

    D-pad / stick: move    A / Enter: open the game's VGCollect page
    Y / Tab: refresh       mouse: click a card to open it
    """

    COLS = 5
    RADIUS = 14

    def __init__(self, rect: pygame.Rect, games) -> None:
        self.rect = pygame.Rect(rect)
        self.games = games
        self.index = 0
        self.job: Optional[recommender.RecommendationJob] = None
        self.covers: Dict[str, Optional[pygame.Surface]] = {}
        self.message = ""

    # ---- state ------------------------------------------------------------------
    def start(self, force: bool = False) -> None:
        """Kick off a (re)calculation. Called when the tab is opened."""
        if self.job is None or force:
            self.job = recommender.RecommendationJob(self.games)
            self.index = 0
            self.message = ""

    @property
    def items(self):
        return self.job.items if self.job else []

    @property
    def selected(self):
        return self.items[self.index] if self.items else None

    @property
    def status(self) -> str:
        if self.message:
            return self.message
        return self.job.status if self.job else ""

    def open_selected(self) -> None:
        r = self.selected
        if not r:
            return
        url = r.url or recommender.search_url(r.title)
        try:
            webbrowser.open(url)
            self.message = f"Opened {r.title} in your browser"
        except Exception as exc:
            self.message = f"Could not open browser: {exc}"

    # ---- input --------------------------------------------------------------------
    def move(self, dcol: int, drow: int) -> None:
        n = len(self.items)
        if not n:
            return
        self.index = min(max(self.index + dcol + drow * self.COLS, 0), n - 1)

    def handle_input(self, inp: InputManager) -> None:
        if inp.pressed(Action.UP): self.move(0, -1)
        if inp.pressed(Action.DOWN): self.move(0, 1)
        if inp.pressed(Action.LEFT): self.move(-1, 0)
        if inp.pressed(Action.RIGHT): self.move(1, 0)
        if inp.pressed(Action.CONFIRM): self.open_selected()
        if inp.pressed(Action.SORT): self.start(force=True)

    def handle_mouse(self, event) -> None:
        if event.type == pygame.MOUSEMOTION:
            for i in range(len(self.items)):
                if self._card_rect(i).collidepoint(event.pos):
                    self.index = i
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for i in range(len(self.items)):
                if self._card_rect(i).collidepoint(event.pos):
                    self.index = i
                    self.open_selected()

    # ---- layout -----------------------------------------------------------------------
    def _card_rect(self, i: int) -> pygame.Rect:
        gap, top = 22, 56
        rows = 2
        cw = (self.rect.w - gap * (self.COLS - 1)) // self.COLS
        ch = (self.rect.h - top - gap * (rows - 1) - 10) // rows
        cw = min(cw, int(ch * 0.72))           # keep box-art proportions
        x0 = self.rect.x + (self.rect.w - (cw * self.COLS + gap * (self.COLS - 1))) // 2
        r, c = divmod(i, self.COLS)
        return pygame.Rect(x0 + c * (cw + gap), self.rect.y + top + r * (ch + gap), cw, ch)

    def _cover(self, rec, size) -> Optional[pygame.Surface]:
        if not rec.cover_file:
            return None
        key = f"{rec.cover_file}@{size}"
        if key not in self.covers:
            try:
                img = pygame.image.load(rec.cover_file).convert()
                iw, ih = img.get_size()
                k = max(size[0] / iw, size[1] / ih)
                img = pygame.transform.smoothscale(img, (max(size[0], round(iw * k)), max(size[1], round(ih * k))))
                crop = pygame.Rect(0, 0, *size)
                crop.center = img.get_rect().center
                self.covers[key] = img.subsurface(crop).copy()
            except Exception:
                self.covers[key] = None
        return self.covers[key]

    # ---- drawing ---------------------------------------------------------------------
    def draw(self, surface, fonts, theme, t: float) -> None:
        head = self.job.heading if self.job else ""
        surface.blit(fonts["body"].render(head, True, theme["text"]), (self.rect.x, self.rect.y + 12))
        if not self.items:
            dots = "." * (int(t * 3) % 4)
            msg = fonts["body"].render(f"Working{dots}", True, theme["text_dim"])
            surface.blit(msg, msg.get_rect(center=self.rect.center))
            return
        for i, rec in enumerate(self.items):
            self._draw_card(surface, i, rec, fonts, theme, t, i == self.index)

    def _draw_card(self, surface, i, rec, fonts, theme, t, focused) -> None:
        r = self._card_rect(i)
        if focused:
            r = r.inflate(10, 10)
        draw_shadow(surface, r, self.RADIUS)
        cover_h = r.h - 70
        art = pygame.Rect(r.x, r.y, r.w, cover_h)

        card = pygame.Surface(r.size, pygame.SRCALPHA)
        pygame.draw.rect(card, theme["panel"], card.get_rect(), border_radius=self.RADIUS)
        img = self._cover(rec, art.size)
        if img:
            card.blit(img, (0, 0))
        else:
            card.blit(vgradient(art.size, theme["button_hover"], theme["card_bottom"]), (0, 0))
            big = pygame.font.Font(None, max(40, art.w // 2))
            letter = big.render(rec.title[:1].upper(), True, theme["text_dim"])
            card.blit(letter, letter.get_rect(center=(art.w // 2, art.h // 2)))
            if self.job and not self.job.done:
                s = fonts["small"].render("loading art...", True, theme["text_dim"])
                card.blit(s, s.get_rect(center=(art.w // 2, art.h - 20)))
        mask = pygame.Surface(r.size, pygame.SRCALPHA)
        pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=self.RADIUS)
        card.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
        surface.blit(card, r.topleft)

        # rating badge
        badge = fonts["small"].render(str(rec.rating), True, theme["text_on"])
        br = badge.get_rect(topright=(r.right - 8, r.y + 8)).inflate(12, 6)
        pygame.draw.rect(surface, theme["accent"], br, border_radius=10)
        surface.blit(badge, badge.get_rect(center=br.center))

        # title / console
        y = r.y + cover_h + 8
        title = self._fit(rec.title, fonts["card"], r.w - 16)
        surface.blit(fonts["card"].render(title, True, theme["text"]), (r.x + 8, y))
        console = fonts["small"].render(rec.console, True, theme["text_dim"])
        surface.blit(console, (r.x + 8, y + 26))

        border = theme["focus"] if focused else theme["border"]
        if focused:
            draw_glow(surface, r, theme["accent"], self.RADIUS, 0.6 + 0.4 * abs(((t * 1.5) % 2) - 1))
        pygame.draw.rect(surface, border, r, width=3 if focused else 1, border_radius=self.RADIUS)

    @staticmethod
    def _fit(text: str, font, width: int) -> str:
        if font.size(text)[0] <= width:
            return text
        while text and font.size(text + "...")[0] > width:
            text = text[:-1]
        return text.rstrip() + "..."
