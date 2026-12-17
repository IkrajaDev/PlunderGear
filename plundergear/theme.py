# -*- coding: utf-8 -*-
# PlunderGear - setup app for Arch Linux + KDE Plasma
# Copyright (C) 2026 Ikraja - GPL-3.0-or-later
"""The look: PlunderHub's own teal palette, Inter font, sidebar + cards."""

import re
import ctypes
import ctypes.util
from pathlib import Path

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GObject, Gtk, Pango

FONT_FAMILY = "Inter"
FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
SPINNER_SVG = Path(__file__).resolve().parent / "assets" / "spinner-wheel.svg"

# same values as PlunderHub's "plunderhub" palette
P = {
    "bg": "#071a1b", "bg_alt": "#0b2426", "bg_raised": "#102f31",
    "accent": "#22d3ac", "accent_rgb": "34, 211, 172",
    "accent_hover": "#1cb897", "fg": "#eaf6f3", "fg_dim": "#7fa39c",
    "on_accent": "#04140f", "warn": "#f0b429", "danger": "#e5534b",
}


def register_fonts() -> None:
    """Make the bundled Inter usable without installing it."""
    try:
        try:            # by its usual name first: find_library runs ldconfig -p (on the window's thread, 12-09)
            fc = ctypes.CDLL("libfontconfig.so.1")
        except OSError:
            fc = ctypes.CDLL(ctypes.util.find_library("fontconfig") or "libfontconfig.so")
        fc.FcConfigAppFontAddFile.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        for f in sorted(FONTS_DIR.glob("*.ttf")):
            fc.FcConfigAppFontAddFile(None, str(f).encode())
    except (OSError, AttributeError):
        pass  # falls back to the system font


CSS = """
window, .background {{ font-family: "{font}", sans-serif; background-color: {bg}; color: {fg}; }}
/* independent of the desktop's colours: a light KDE scheme (Manjaro's default) paints labels and buttons
   dark through GTK's colour module - ours take their colour from where they sit */
label {{ color: inherit; }}
button {{ background-image: none; background-color: rgba({accent_rgb}, 0.08); color: {fg};
          border: 1px solid rgba({accent_rgb}, 0.22); box-shadow: none; text-shadow: none; }}
button:hover {{ background-color: rgba({accent_rgb}, 0.16); }}
headerbar button.titlebutton {{ background-color: transparent; border-color: transparent; color: {fg}; }}
headerbar button.titlebutton:hover {{ background-color: rgba({accent_rgb}, 0.16); }}
headerbar button.titlebutton image {{ color: {fg}; -gtk-icon-style: symbolic; }}
button:disabled {{ color: {fg_dim}; background-color: rgba({accent_rgb}, 0.04); }}
entry {{ background-color: {bg_raised}; color: {fg}; border-color: rgba({accent_rgb}, 0.25); }}
entry image {{ color: {fg_dim}; }}
/* a light desktop theme (Breeze light) paints the spin button white with dark text over our dark card */
spinbutton {{ background-color: {bg_raised}; color: {fg}; border-color: rgba({accent_rgb}, 0.25); }}
spinbutton entry {{ background: none; border: none; box-shadow: none; color: {fg}; }}
spinbutton button {{ background: none; border: none; box-shadow: none; color: {fg}; }}
spinbutton button:hover {{ background-color: rgba({accent_rgb}, 0.16); }}
spinbutton button:disabled {{ color: {fg_dim}; }}
tooltip, tooltip * {{ color: {fg}; }}
headerbar {{ background: {bg_alt}; border-bottom: 1px solid rgba({accent_rgb}, 0.12); box-shadow: none; }}
headerbar .title {{ font-weight: 700; }}
/* a light desktop theme (Manjaro's Breeze + KDE's colour module) colours labels itself - ours stay readable */
headerbar .title, headerbar .subtitle {{ color: {fg}; }}
headerbar .subtitle {{ color: {fg_dim}; }}
headerbar button {{ color: {fg}; }}

.sidebar {{ background-color: {bg_alt}; border-right: 1px solid rgba({accent_rgb}, 0.10); }}
.sidebar list {{ background: transparent; }}
.sidebar row {{ background-color: transparent; border-radius: 12px; margin: 2px 10px; padding: 8px 10px;
               transition: background-color 120ms ease; }}
.sidebar row:hover {{ background-color: rgba({accent_rgb}, 0.08); }}
.sidebar row:selected {{ background-color: rgba({accent_rgb}, 0.18); }}
.sidebar row.side-group-row, .sidebar row.side-group-row:hover {{ background-color: transparent; }}
.sidebar row image {{ color: {accent}; }}
.side-title {{ font-weight: 700; font-size: 15px; color: {fg}; }}
button.brand-btn {{ background: none; border: 1px solid transparent; box-shadow: none; padding: 8px;
                   border-radius: 12px; transition: background-color 120ms ease; }}
button.brand-btn:hover {{ background-color: rgba({accent_rgb}, 0.12); }}
.bug-card {{ padding: 24px 26px 22px 26px; }}
.bug-badge {{ background-color: rgba({accent_rgb}, 0.16); border-radius: 999px; min-width: 56px; min-height: 56px; }}
button.bug-close {{ background-color: rgba({accent_rgb}, 0.08); border: none; box-shadow: none; border-radius: 999px;
                    min-width: 34px; min-height: 34px; padding: 0; }}
button.bug-close:hover {{ background-color: rgba({accent_rgb}, 0.18); }}
.bug-step {{ background-color: {bg_alt}; border: 1px solid rgba({accent_rgb}, 0.13); border-radius: 14px;
             padding: 12px 14px; }}
.bug-step-num {{ color: {accent}; font-size: 30px; font-weight: 800; }}
.bug-step-title {{ font-size: 15px; font-weight: 700; }}
.bug-step-text, .bug-small {{ color: {fg_dim}; font-size: 13.5px; }}
.bug-privacy {{ background-color: rgba({accent_rgb}, 0.07); border: 1px solid rgba({accent_rgb}, 0.35);
                border-radius: 14px; padding: 12px 16px; }}
.bug-info {{ background-color: {bg_alt}; border: 1px solid rgba({accent_rgb}, 0.13); border-radius: 14px;
             padding: 8px 10px 8px 14px; }}
.bug-section {{ font-size: 15px; font-weight: 700; }}
button.bug-toggle {{ background: none; border: none; box-shadow: none; padding: 4px 2px; }}
button.po-dialog-cancel.bug-pill {{ border-radius: 999px; padding: 7px 18px; font-weight: 700; }}
button.po-dialog-cancel.bug-small-pill {{ padding: 4px 14px; border-radius: 999px; font-weight: 700; }}
.notes-line {{ font-size: 14.5px; }}
.notes-code {{ font-size: 13.5px; background-color: rgba({accent_rgb}, 0.06); border-radius: 10px; padding: 8px 12px; }}
button.notes-gh {{ background: none; border: none; box-shadow: none; color: {fg_dim}; padding: 4px 2px; }}
button.notes-gh:hover {{ color: {accent}; }}
button.notes-go {{ border-radius: 999px; padding: 8px 22px; font-weight: 800; font-size: 15px; }}
.bug-mail-address {{ color: {accent}; font-size: 15px; font-weight: 700; }}
.top-pill {{ background-color: {bg_raised}; border: 1px solid rgba({accent_rgb}, 0.16); border-radius: 999px;
             padding: 3px; }}
.top-pill button {{ background-image: none; background-color: transparent; border-color: transparent; box-shadow: none;
                    border-radius: 999px; min-height: 30px; padding: 0 14px; font-weight: 700; }}
.top-pill button:hover {{ background-color: rgba({accent_rgb}, 0.14); }}
.about-banner {{ padding: 36px 24px 30px 24px; }}
.about-name {{ font-size: 34px; font-weight: 800; }}
.about-slogan {{ font-size: 17px; font-weight: 700; }}
.about-sub {{ color: {fg_dim}; font-size: 13.5px; }}
button.about-pill {{ background-image: none; background-color: rgba(7, 26, 27, 0.55);
                     border: 1px solid rgba({accent_rgb}, 0.35); border-radius: 999px; padding: 6px 15px;
                     font-weight: 600; box-shadow: none; }}
button.about-pill:hover {{ background-color: rgba({accent_rgb}, 0.20); }}
button.about-pill.about-pill-small {{ background-color: rgba({accent_rgb}, 0.08); padding: 4px 13px; margin-top: 4px; }}
.about-card-icon {{ background-color: rgba({accent_rgb}, 0.12); border-radius: 999px; min-width: 34px;
                    min-height: 34px; }}
.wt-more {{ background-color: {bg_alt}; border: 1px solid rgba({accent_rgb}, 0.12); border-radius: 14px;
            padding: 10px 12px; }}
.wt-more-icon {{ background-color: rgba({accent_rgb}, 0.12); border-radius: 999px; min-width: 38px; min-height: 38px; }}
.wt-more-name {{ font-size: 14.5px; font-weight: 700; }}
.wt-more-line {{ color: {fg_dim}; font-size: 12.5px; }}
.welcome-card {{ padding: 26px 30px 20px 30px; }}
.wt-ahoy {{ font-size: 31px; font-weight: 800; }}
.wt-slogan {{ font-size: 19px; font-weight: 700; margin-top: 2px; }}
.wt-title {{ font-size: 25px; font-weight: 800; }}
.wt-text {{ color: {fg_dim}; font-size: 15px; }}
.welcome-quiet {{ color: {fg_dim}; font-size: 12.5px; }}
button.welcome-quiet-btn {{ background: none; border: none; box-shadow: none; color: {fg_dim}; font-size: 12.5px;
                            padding: 2px 6px; }}
button.welcome-quiet-btn:hover {{ color: {fg}; }}
button.welcome-link {{ border-radius: 999px; padding: 6px 16px; font-size: 13.5px; font-weight: 600; }}
button.welcome-skip {{ background: none; border: none; box-shadow: none; color: {fg_dim}; padding: 8px 12px;
                       font-weight: 600; }}
button.welcome-skip:hover {{ color: {fg}; background-color: rgba({accent_rgb}, 0.08); }}
button.welcome-next {{ border-radius: 999px; padding: 8px 10px 8px 22px; font-weight: 700; font-size: 15px; }}
.wt-key {{ background-color: rgba(4, 20, 15, 0.16); border-radius: 6px; padding: 1px 7px; font-size: 11px;
           font-weight: 700; }}
.wt-check {{ background-color: {bg_alt}; border-radius: 16px; padding: 14px 18px;
             border: 1px solid rgba({accent_rgb}, 0.13); }}
.wt-check-icon {{ background-color: rgba({accent_rgb}, 0.10); border-radius: 999px; min-width: 46px;
                  min-height: 46px; }}
.wt-check-what {{ color: {fg_dim}; font-size: 11px; font-weight: 700; letter-spacing: 1.5px; }}
.wt-check-name {{ font-size: 16px; font-weight: 700; }}
.wt-check-note {{ color: {fg_dim}; font-size: 13.5px; }}
.wt-pill-ok, .wt-pill-warn, .wt-pill-bad {{ border-radius: 999px; padding: 4px 13px; font-size: 12.5px;
                                            font-weight: 700; }}
.wt-pill-ok {{ color: {accent}; background-color: rgba({accent_rgb}, 0.15); }}
.wt-pill-warn {{ color: {warn}; background-color: rgba(240, 180, 41, 0.15); }}
.wt-pill-bad {{ color: {danger}; background-color: rgba(229, 83, 75, 0.15); }}
.wt-verdict {{ font-size: 15px; font-weight: 700; }}
.wt-verdict-ok {{ color: {accent}; }}
.wt-verdict-part {{ color: {warn}; }}
.wt-verdict-no {{ color: {danger}; }}
.wt-chip {{ background-color: rgba({accent_rgb}, 0.08); border: 1px solid rgba({accent_rgb}, 0.20);
            border-radius: 999px; padding: 6px 15px; font-weight: 600; }}
.update-card {{ background-image: linear-gradient(160deg, rgba({accent_rgb}, 0.20), rgba({accent_rgb}, 0.06));
                border: 1px solid rgba({accent_rgb}, 0.45); border-radius: 16px; padding: 12px; }}
.update-title {{ color: {fg}; font-size: 13px; font-weight: 800; }}
.update-card image {{ color: {accent}; }}
.update-note {{ color: {fg_dim}; font-size: 12px; }}
.update-err {{ color: {fg}; font-size: 12px; }}
.update-card button {{ background-image: none; border-radius: 999px; padding: 4px 8px; font-size: 12px; font-weight: 700;
                       box-shadow: none; text-shadow: none; }}
.update-card button.update-go {{ background-color: {accent}; color: {on_accent}; border: 1px solid {accent}; }}
.update-card button.update-go:hover {{ background-color: shade({accent}, 1.08); }}
.update-card button.update-more {{ background-color: transparent; color: {fg}; border: 1px solid rgba({accent_rgb}, 0.35); }}
.update-card button.update-more:hover {{ background-color: rgba({accent_rgb}, 0.14); }}
.update-card progressbar progress {{ background-image: none; background-color: {accent}; box-shadow: none; }}
.side-sub {{ color: {fg_dim}; font-size: 12px; }}
.side-count {{ color: #1a1200; background-color: {warn}; font-size: 11px; font-weight: 800; padding: 1px 8px;
               border-radius: 999px; }}
.news-tag {{ color: #1a1200; background-color: {warn}; font-size: 10px; font-weight: 800;
             padding: 2px 8px; border-radius: 999px; }}
.news-tag.tag-sm {{ font-size: 9px; padding: 1px 6px; }}
.news-tag.news-tag-new {{ color: {on_accent}; background-color: {accent}; }}
.card.news-manual {{ border-color: rgba(240, 180, 41, 0.6); background-image: linear-gradient(120deg, rgba(240, 180, 41, 0.12), {bg_raised} 60%); }}
checkbutton check {{ min-width: 18px; min-height: 18px; border-radius: 5px; background-image: none;
                     background-color: transparent; border: 2px solid rgba({accent_rgb}, 0.55); color: transparent;
                     -gtk-icon-shadow: none; box-shadow: none; }}
checkbutton check:checked {{ background-color: {accent}; border-color: {accent}; color: {on_accent}; }}
button.news-row {{ background-image: none; background-color: {bg_raised}; border: 1px solid rgba({accent_rgb}, 0.12);
                  border-radius: 12px; padding: 12px 16px; }}
button.news-row:hover {{ border-color: rgba({accent_rgb}, 0.45); }}
button.fold-head {{ background-image: none; background-color: transparent; border: none; box-shadow: none;
    padding: 4px 6px; margin-left: -6px; }}
button.fold-head:hover {{ background-color: rgba({accent_rgb}, 0.08); }}
.fold-arrow {{ font-size: 18px; font-weight: 800; color: {accent}; min-width: 14px; }}
button.drive-card {{ background-image: none; background-color: {bg_raised}; border: 2px solid rgba({accent_rgb}, 0.10);
                     border-radius: 16px; padding: 12px 14px; box-shadow: none;
                     transition: background-color 120ms ease, border-color 120ms ease; }}
button.drive-card:hover {{ border-color: rgba({accent_rgb}, 0.40); }}
button.drive-card.drive-card-on {{ border-color: {accent}; background-color: rgba({accent_rgb}, 0.12); }}
.card.part-list {{ padding: 8px 6px; }}
.part-head {{ padding: 6px 8px; }}
button.part-row-btn {{ background-image: none; background-color: transparent; border: none; border-radius: 10px;
                       padding: 8px 8px; box-shadow: none; border-top: 1px solid rgba({accent_rgb}, 0.06); }}
button.part-row-btn:hover {{ background-color: rgba({accent_rgb}, 0.07); }}
button.part-row-btn.part-row-on {{ background-color: rgba({accent_rgb}, 0.16); }}
button.text-link {{ padding: 0; min-height: 0; background: none; border: none; box-shadow: none;
  color: {accent}; }}
button.text-link:hover {{ background: none; text-decoration-line: underline; }}
button.text-link label {{ text-decoration-line: underline; }}
levelbar.used-bar block {{ min-height: 5px; border-radius: 3px; border: none; }}
levelbar.used-bar block.filled, levelbar.used-bar block.low, levelbar.used-bar block.high,
levelbar.used-bar block.full, levelbar.used-bar trough block.filled {{ background-color: {accent};
  background-image: none; border: none; box-shadow: none; }}
levelbar.used-bar block.empty, levelbar.used-bar trough block.empty {{ background-color: rgba({accent_rgb}, 0.12);
  background-image: none; box-shadow: none; }}
levelbar.used-bar trough {{ border: none; background: none; padding: 0; }}
.card.pending-card {{ border-color: rgba(240, 180, 41, 0.55);
                      background-image: linear-gradient(120deg, rgba(240, 180, 41, 0.12), {bg_raised} 60%); }}
.news-tag.danger-tag {{ background-color: {danger}; color: #1a0503; }}
entry.holds-entry, spinbutton.holds-entry {{ min-height: 36px; border-radius: 10px; background-color: {bg_alt};
                     color: {fg}; border: 1px solid rgba({accent_rgb}, 0.25); box-shadow: none; }}
spinbutton.holds-entry entry {{ background: none; border: none; box-shadow: none; color: {fg}; }}
spinbutton.holds-entry button {{ background: none; border: none; box-shadow: none; color: {accent}; }}
button.po-choice.fs-choice {{ padding: 10px 10px; }}
button.news-row.news-manual {{ border-color: rgba(240, 180, 41, 0.6); }}
.news-body {{ font-size: 14px; color: {fg}; }}
progressbar.bar-warn progress {{ background-image: none; background-color: {warn}; }}
switch {{ background-image: none; background-color: rgba({accent_rgb}, 0.12); border: 1px solid rgba({accent_rgb}, 0.35);
          border-radius: 999px; }}
switch:checked {{ background-color: {accent}; border-color: {accent}; }}
switch slider {{ background-image: none; background-color: {fg}; border-radius: 999px; border: none; box-shadow: none; }}
.card.card-off {{ opacity: 0.45; }}
entry.alias-entry {{ font-family: monospace; font-weight: 700; }}
.clean-warn {{ color: {warn}; font-size: 12px; font-weight: 600; }}
.clean-size {{ font-size: 15px; font-weight: 800; color: {accent}; }}
.clean-names {{ font-size: 12px; }}
.card.upd-row {{ padding: 10px 14px; }}
button.news-link {{ padding: 0; color: {accent}; }}
.side-soon {{ color: {fg_dim}; font-size: 10px; font-weight: 700; }}
entry.side-search {{ border-radius: 10px; padding: 4px 8px; }}
/* the top bar (user 12-04: PlunderHub's) - no title bar above it */
.titlebar-stub {{ min-height: 0; padding: 0; margin: 0; border: none; background: none; box-shadow: none; }}
.top-bar {{ background-color: {bg}; }}
entry.top-search {{ border-radius: 999px; padding: 4px 14px; min-height: 30px; background-color: {bg_raised};
                    border: 1px solid rgba({accent_rgb}, 0.16); }}
entry.top-search:focus {{ border-color: rgba({accent_rgb}, 0.55); }}
.top-winctl button {{ background-image: none; background-color: transparent; border-color: transparent;
                      box-shadow: none; border-radius: 999px; min-height: 30px; min-width: 30px; padding: 0 6px; }}
.top-winctl button:hover {{ background-color: rgba({accent_rgb}, 0.14); }}
.top-winctl button.window-close-btn:hover {{ background-color: #e5534b; }}
/* a toolbar pill (Deck's Customise | Refresh), PlunderHub's home toolbar */
.tool-pill {{ background-color: {bg_raised}; border: 1px solid rgba({accent_rgb}, 0.16); border-radius: 999px;
              padding: 3px; }}
.tool-pill button {{ background-image: none; background-color: transparent; border-color: transparent;
                     box-shadow: none; border-radius: 999px; min-height: 30px; padding: 0 12px; color: {fg}; }}
.tool-pill button:hover {{ background-color: rgba({accent_rgb}, 0.14); }}
.tool-pill button.pill-on {{ background-color: {accent}; color: {on_accent}; }}
.tool-pill button:disabled {{ opacity: 0.45; }}
separator.tool-pill-sep {{ margin: 6px 2px; min-width: 1px; background-color: rgba({accent_rgb}, 0.30); }}
.side-hit {{ padding: 8px 14px; }}
list.side-hits, .side-hits {{ background: none; }}
.search-flash {{ border-color: {accent}; background-color: rgba({accent_rgb}, 0.22); border-radius: 12px; }}
.side-group {{ color: {fg_dim}; font-size: 10px; font-weight: 800; margin: 14px 0 2px 24px; }}
row:disabled, list row.side-group-row {{ background: none; }}
.brand {{ font-size: {brand_px}px; font-weight: 800; }}
.brand-os {{ color: {accent}; }}
.brand-sub {{ color: {fg_dim}; font-size: 12px; }}
.beta-pill {{ color: {accent}; border: 1px solid rgba({accent_rgb}, 0.55); border-radius: 999px;
              padding: 0 7px; font-size: {pill_px}px; font-weight: 800; letter-spacing: 1px; }}

/* Desktop > PlunderOS (user 12-04) */
.os-kicker {{ color: {accent}; font-size: 11px; font-weight: 800; letter-spacing: 3px; }}
.os-word {{ font-size: 46px; font-weight: 800; letter-spacing: 1px; }}
.os-sub {{ color: {fg}; font-size: 15px; }}
.os-status {{ color: {fg}; font-size: 13px; font-weight: 600; }}
.os-section {{ color: {accent}; font-size: 11px; font-weight: 800; letter-spacing: 3px; }}
.os-tile {{ background-color: rgba(255, 255, 255, 0.03); border: 1px solid rgba({accent_rgb}, 0.12);
            border-radius: 16px; padding: 16px 18px; }}
.os-hero button:disabled {{ opacity: 0.4; }}
.card.os-warn {{ border-color: rgba(229, 83, 75, 0.55); }}
.os-tile.os-tile-off {{ opacity: 0.55; }}
.os-tile.os-tile-on {{ border-color: rgba({accent_rgb}, 0.50); background-color: rgba({accent_rgb}, 0.07); }}

.page-title {{ font-size: 30px; font-weight: 800; }}
.page-sub {{ color: {fg_dim}; font-size: 15px; }}

.card {{ background-color: {bg_raised}; border-radius: 18px; padding: 18px 20px;
         border: 1px solid rgba({accent_rgb}, 0.10); }}
.pg-narrow .card {{ padding: 16px 14px; }}
.pg-narrow .card.part-list {{ padding: 8px 6px; }}
.pg-narrow .card.upd-row {{ padding: 10px 14px; }}
.card-title {{ color: {fg_dim}; font-size: 12px; font-weight: 700; }}
.card-value {{ font-size: 17px; font-weight: 600; }}
.card-note {{ color: {fg_dim}; font-size: 13px; }}
.card-icon {{ color: {accent}; }}
.card.hero {{ background-image: linear-gradient(120deg, rgba({accent_rgb}, 0.22), {bg_raised} 70%);
              border: 1px solid rgba({accent_rgb}, 0.28); }}
.card.hero.bad {{ background-image: linear-gradient(120deg, rgba(229, 83, 75, 0.25), {bg_raised} 70%);
                  border-color: rgba(229, 83, 75, 0.35); }}
.hero-title {{ font-size: 22px; font-weight: 800; }}
.ok {{ color: {accent}; }}
.warn {{ color: {warn}; }}
.bad {{ color: {danger}; }}

.disk-row {{ padding: 8px 0; border-top: 1px solid rgba({accent_rgb}, 0.08); }}
.disk-name {{ font-weight: 600; }}
.pill {{ background-color: rgba({accent_rgb}, 0.14); color: {accent}; border-radius: 999px;
         padding: 2px 10px; font-size: 12px; font-weight: 600; }}
.pill.dim {{ background-color: rgba(127, 163, 156, 0.14); color: {fg_dim}; }}

button.accent {{ background-image: none; background-color: {accent}; color: {on_accent};
                 border: none; border-radius: 10px; padding: 6px 16px; font-weight: 700;
                 transition: background-color 120ms ease; }}
button.accent:hover {{ background-color: {accent_hover}; }}
button.flat-round {{ border-radius: 10px; }}
button.flat-round.suggested {{ background-color: {accent}; color: {on_accent}; border-color: {accent}; font-weight: 700; }}
/* Deck: small cards + edit mode (11-30) */
button.status-card.status-small {{ padding: 9px 12px; border-radius: 12px; }}
.card.mini-card {{ padding: 12px 14px 8px 14px; border-radius: 14px; }}
.mini-value {{ font-size: 15px; font-weight: 700; color: {accent}; }}
.card.deck-edit-bar {{ padding: 12px 18px; border: 1px dashed rgba({accent_rgb}, 0.45); }}
.deck-edit-card {{ border: 1px dashed rgba({accent_rgb}, 0.55); }}
.deck-edit-card.deck-edit-hidden {{ opacity: 0.38; border-style: dotted; }}
.deck-edit-card.deck-drop-before {{ border-left: 4px solid {accent}; }}
.deck-edit-card.deck-drop-after {{ border-right: 4px solid {accent}; }}
eventbox.deck-edit-box {{ background: none; }}
.deck-edit-card.deck-edit-fixed {{ border-style: solid; border-color: rgba({accent_rgb}, 0.18); }}
button.deck-eye {{ background-color: {bg}; border: 1px solid rgba({accent_rgb}, 0.45);
                   border-radius: 14px; padding: 0; min-width: 0; min-height: 0; }}
button.deck-eye:hover {{ background-color: rgba({accent_rgb}, 0.25); }}
button.deck-eye.deck-eye-off {{ color: {fg_dim}; }}

.soon-item {{ font-size: 15px; }}
.soon-dot {{ color: {accent}; font-weight: 800; }}

.cargo-top {{ padding: 28px 32px 12px 32px; }}
entry.cargo-search {{ min-height: 44px; font-size: 16px; border-radius: 14px; padding: 0 14px;
                      background-color: {bg_raised}; color: {fg}; border: 1px solid rgba({accent_rgb}, 0.25);
                      box-shadow: none; }}
entry.cargo-search:focus {{ border-color: {accent}; }}
flowboxchild {{ padding: 0; }}
button.chip {{ background-image: none; background-color: rgba({accent_rgb}, 0.08); color: {fg};
               border: 1px solid rgba({accent_rgb}, 0.16); border-radius: 999px; padding: 4px 14px;
               box-shadow: none; text-shadow: none; transition: background-color 120ms ease; }}
button.chip:hover {{ background-color: rgba({accent_rgb}, 0.16); }}
button.chip.chip-on, button.chip:checked {{ background-color: {accent}; color: {on_accent}; border-color: {accent}; }}
button.chip:disabled {{ opacity: 0.4; background-color: rgba({accent_rgb}, 0.04); }}
button.cat-card {{ padding: 20px 20px 16px 20px; }}
.cat-icon {{ color: {accent}; -gtk-icon-shadow: 0 0 10px rgba({accent_rgb}, 0.45); }}
.cat-name {{ font-size: 17px; font-weight: 800; }}
.cat-count {{ color: {accent}; font-size: 12px; font-weight: 700; }}
.hint-card {{ background-image: linear-gradient(120deg, rgba({accent_rgb}, 0.16), {bg_raised} 65%);
              border-color: rgba({accent_rgb}, 0.25); }}
button.back-to-top {{ background-image: none; background-color: {accent}; color: {on_accent};
                     border: none; border-radius: 999px; min-width: 44px; min-height: 44px; padding: 0;
                     box-shadow: 0 4px 14px rgba(0, 0, 0, 0.45); transition: background-color 120ms ease; }}
button.back-to-top:hover {{ background-color: {accent_hover}; }}
button.back-to-top image {{ color: {on_accent}; -gtk-icon-style: symbolic; }}
button.danger {{ background-image: none; background-color: {danger}; color: #1a0503; border: none;
                 border-radius: 10px; padding: 6px 16px; font-weight: 700; transition: background-color 120ms ease; }}
button.danger:hover {{ background-color: #f06a62; }}
.queue-bar {{ background-color: {bg_alt}; border-top: 1px solid rgba({accent_rgb}, 0.25); padding: 14px 32px; }}
/* programs picked together + the floating job card (user 12-15) */
.job-card {{ background-color: {bg_raised}; border: 1px solid rgba({accent_rgb}, 0.28); border-radius: 20px;
             padding: 14px 18px; box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45); }}
.job-title {{ font-size: 15px; font-weight: 700; }}
.job-step {{ color: {fg_dim}; font-size: 13px; }}
.job-step.bad {{ color: {danger}; }}
.job-count {{ background-color: rgba({accent_rgb}, 0.16); color: {accent}; border-radius: 999px; padding: 1px 10px;
              font-size: 12px; font-weight: 800; }}
.pick-tray {{ background-color: {bg_raised}; border: 1px solid rgba({accent_rgb}, 0.45); border-radius: 999px;
              padding: 8px 10px 8px 12px; box-shadow: 0 10px 28px rgba(0, 0, 0, 0.55); }}
button.pick-icons {{ background-color: transparent; border: none; padding: 2px 4px; border-radius: 999px; }}
button.pick-icons:hover {{ background-color: rgba({accent_rgb}, 0.12); }}
.pick-icon {{ background-color: {bg_alt}; border-radius: 999px; padding: 3px; border: 2px solid {bg_raised}; }}
.pick-more {{ color: {fg_dim}; font-size: 12px; font-weight: 800; }}
.pick-count {{ font-size: 15px; font-weight: 800; }}
.pick-note {{ color: {fg_dim}; font-size: 12px; }}
button.pick-go {{ border-radius: 999px; padding: 8px 20px; font-size: 14px; font-weight: 800; }}
button.pick-clear {{ border-radius: 999px; }}
.pick-pop-title {{ font-size: 13px; font-weight: 800; color: {fg_dim}; margin-bottom: 4px; }}
.pick-row {{ padding: 4px 2px; }}
.pick-row-name {{ font-weight: 700; }}
button.pick-x {{ background-color: transparent; border: none; border-radius: 999px; padding: 4px; }}
button.pick-x:hover {{ background-color: rgba(229, 83, 75, 0.18); }}
button.pick-mark {{ background-color: transparent; background-image: none; border: none; box-shadow: none;
                    padding: 0; min-width: 0; min-height: 0; border-radius: 999px; }}
button.pick-mark:hover {{ background-color: rgba({accent_rgb}, 0.18); }}
button.app-card.picked {{ border-color: {accent}; background-color: #123c39; }}
button.app-row {{ padding: 14px 16px; }}
.app-row-box {{ background-color: {bg_raised}; border-radius: 16px; padding: 14px 16px;
                border: 1px solid rgba({accent_rgb}, 0.10); transition: background-color 120ms ease, border-color 120ms ease; }}
.app-row-box:hover {{ background-color: #143a3c; border-color: rgba({accent_rgb}, 0.35); }}
.app-row-box.picked {{ border-color: {accent}; background-color: #123c39; }}
.pg-narrow .app-row-box {{ padding: 12px 12px; }}
/* a program's page (user 12-15): hero on top, pill buttons */
.detail-hero {{ background-image: linear-gradient(125deg, {bg_raised} 0%, {bg_raised} 45%, rgba({accent_rgb}, 0.20) 100%);
                border: 1px solid rgba({accent_rgb}, 0.22); border-radius: 26px; padding: 28px 30px; }}
.detail-icon {{ -gtk-icon-shadow: 0 6px 18px rgba(0, 0, 0, 0.55); }}
.detail-name {{ font-size: 32px; font-weight: 800; }}
.detail-sub {{ font-size: 16px; color: {fg}; opacity: 0.82; }}
.detail-dev {{ font-size: 13px; color: {fg_dim}; }}
button.hero-action {{ border-radius: 999px; padding: 11px 30px; font-size: 15px; font-weight: 800; min-width: 150px; }}
button.accent.hero-action {{ box-shadow: 0 6px 20px rgba({accent_rgb}, 0.30); }}
button.chip.hero-action {{ background-color: rgba({accent_rgb}, 0.06); border: 1.5px solid rgba({accent_rgb}, 0.55);
                           color: {accent}; }}
button.chip.hero-action.picked-chip {{ background-color: {accent}; color: {on_accent}; border-color: {accent}; }}
button.danger.hero-action {{ background-color: transparent; color: {danger}; border: 1.5px solid rgba(229, 83, 75, 0.6); }}
button.danger.hero-action:hover {{ background-color: rgba(229, 83, 75, 0.14); }}
.src-pkg {{ font-size: 13px; color: {fg_dim}; font-weight: 600; }}
button.web-chip {{ border-radius: 999px; padding: 6px 16px; }}
.pg-narrow .detail-hero {{ padding: 18px 18px; border-radius: 20px; }}
.pg-narrow .detail-name {{ font-size: 25px; }}
.pg-narrow .detail-sub {{ font-size: 14px; }}
.pg-narrow button.hero-action {{ min-width: 0; padding: 10px 22px; }}
.pg-narrow .pick-tray {{ padding: 6px 8px; }}
.pick-tray.wide {{ border-radius: 22px; padding: 10px 12px; }}
.pg-narrow .job-card {{ padding: 12px 12px; }}
button.pick-pill {{ background-image: none; background-color: rgba({accent_rgb}, 0.10); color: {accent};
                    border: 1.5px solid rgba({accent_rgb}, 0.55); border-radius: 999px; padding: 6px 12px;
                    font-weight: 800; font-size: 13px; box-shadow: none; }}
button.pick-pill:hover {{ background-color: rgba({accent_rgb}, 0.22); }}
button.pick-pill.on {{ background-color: {accent}; color: {on_accent}; border-color: {accent}; }}
button.pick-pill.on:hover {{ background-color: {accent_hover}; }}
button.pick-pill:disabled {{ background-color: transparent; border-color: rgba({accent_rgb}, 0.25); color: {fg_dim}; }}
button.pick-pill:disabled label {{ color: {fg_dim}; }}
button.chip.picked-chip {{ background-color: rgba({accent_rgb}, 0.22); border-color: {accent}; color: {accent}; }}
textview.queue-log, textview.queue-log text {{ background-color: {bg}; color: {fg_dim}; font-size: 12px; }}
.fallback-icon {{ color: {accent}; -gtk-icon-shadow: 0 2px 6px rgba(0, 0, 0, 0.45); }}
.source-logo {{ -gtk-icon-shadow: 0 2px 6px rgba(0, 0, 0, 0.45); }}
dialog.po-dialog, dialog.po-dialog > box {{ background-color: {bg_raised}; }}
dialog.po-dialog {{ border: 1px solid rgba({accent_rgb}, 0.35); }}
.po-dialog-body {{ padding: 30px 34px 26px 34px; min-width: 380px; }}
.po-dialog-title {{ font-size: 22px; font-weight: 800; }}
.po-dialog-text {{ color: {fg_dim}; font-size: 15px; }}
.off-head {{ color: {fg_dim}; font-size: 13px; font-weight: 700; }}
.off-row {{ background-color: {bg_alt}; border-radius: 14px; padding: 12px 16px;
            border: 1px solid rgba({accent_rgb}, 0.12); }}
.off-arrow {{ color: {accent}; font-size: 22px; font-weight: 800; }}
.off-arrow-text {{ color: {fg_dim}; font-size: 13px; }}
.off-mark-text {{ font-size: 13px; font-weight: 700; }}
.off-gone {{ padding: 4px 4px 0 4px; }}
button.po-dialog-cancel {{ background-image: none; background-color: rgba({accent_rgb}, 0.08); color: {fg};
                           border: 1px solid rgba({accent_rgb}, 0.18); border-radius: 10px; padding: 8px 16px;
                           box-shadow: none; transition: background-color 120ms ease; }}
textview.exact-view, textview.exact-view text {{ background-color: {bg}; color: {fg_dim}; font-family: monospace;
                                                  font-size: 12px; }}
textview.exact-view {{ border-radius: 12px; }}
textview.exact-view text {{ background-color: transparent; }}
button.po-dialog-cancel.exact-btn {{ padding: 4px 14px; border-radius: 999px; font-size: 13px; }}
button.po-dialog-cancel:hover {{ background-color: rgba({accent_rgb}, 0.16); }}
dialog.po-dialog button.accent, dialog.po-dialog button.danger {{ padding: 8px 16px; }}
dialog.po-dialog button.accent:disabled {{ opacity: 0.4; }}
button.po-choice {{ background-image: none; background-color: {bg_alt}; border: 2px solid rgba({accent_rgb}, 0.12);
                    border-radius: 16px; padding: 16px 12px; box-shadow: none;
                    transition: background-color 120ms ease, border-color 120ms ease; }}
button.po-choice:hover {{ border-color: rgba({accent_rgb}, 0.45); }}
button.po-choice.po-choice-on {{ border-color: {accent}; background-color: rgba({accent_rgb}, 0.12);
                                 box-shadow: 0 0 12px rgba({accent_rgb}, 0.35); }}
.po-choice-title {{ font-size: 17px; font-weight: 800; }}
.po-choice-text {{ color: {fg_dim}; font-size: 13px; }}
button.shot {{ background-image: none; background-color: {bg_raised}; border: 1px solid rgba({accent_rgb}, 0.12);
               border-radius: 12px; padding: 0; box-shadow: none; transition: border-color 120ms ease; }}
button.shot:hover {{ border-color: rgba({accent_rgb}, 0.55); }}
.pick-tray.rm-tray {{ border-color: rgba(232, 84, 74, 0.55); }}
button.pick-pill.rm {{ background-color: rgba(232, 84, 74, 0.08); color: #f08a80; border-color: rgba(232, 84, 74, 0.45); }}
button.pick-pill.rm:hover {{ background-color: rgba(232, 84, 74, 0.14); border-color: rgba(232, 84, 74, 0.8); }}
button.pick-pill.rm.on {{ background-image: none; background-color: #e8544a; color: #1a0907; border-color: #e8544a; }}
.app-row-box.rm-picked {{ border-color: rgba(232, 84, 74, 0.85); background-color: #2a2422; }}
.rm-row {{ padding: 4px 2px; }}
.rm-all {{ font-weight: 700; margin-bottom: 4px; }}
button.back-btn {{ background-image: none; background-color: rgba({accent_rgb}, 0.07);
                  border: 1px solid rgba({accent_rgb}, 0.20); border-radius: 999px; padding: 4px 16px 4px 4px;
                  box-shadow: none; transition: background-color 140ms ease, border-color 140ms ease; }}
button.back-btn:hover {{ background-color: rgba({accent_rgb}, 0.15); border-color: rgba({accent_rgb}, 0.55); }}
button.back-btn:active {{ background-color: rgba({accent_rgb}, 0.24); }}
.back-ico {{ background-color: rgba({accent_rgb}, 0.16); border-radius: 999px; color: {accent}; }}
button.back-btn:hover .back-ico {{ background-color: rgba({accent_rgb}, 0.30); }}
.back-text {{ font-weight: 700; font-size: 14px; }}
.lightbox {{ background-color: rgba(3, 12, 13, 0.88); }}
button.lb-btn {{ background-image: none; background-color: rgba(20, 58, 60, 0.92); border: 1px solid rgba({accent_rgb}, 0.35);
                border-radius: 999px; min-width: 46px; min-height: 46px; padding: 0; box-shadow: none;
                transition: background-color 120ms ease, border-color 120ms ease; }}
button.lb-btn:hover {{ background-color: rgba(30, 80, 80, 0.98); border-color: {accent}; }}
.lb-count {{ background-color: rgba(20, 58, 60, 0.92); border-radius: 999px; padding: 4px 14px; font-weight: 700; }}
.app-state.update {{ color: {warn}; }}
button.chip.chip-update {{ border-color: rgba(240, 180, 41, 0.55); color: {warn}; }}
button.chip.chip-update:checked {{ background-color: {warn}; color: #1a1200; border-color: {warn}; }}
.check-ok {{ color: {accent}; }}
.check-warn {{ color: {warn}; }}
.check-info {{ color: #7fb2ff; }}
.card.check-row {{ padding: 14px 18px; }}
/* AUR variant window: each package a card, the picked one lit (11-30) */
radiobutton.variant-card, button.variant-card {{ background-image: none; background-color: rgba({accent_rgb}, 0.05);
    border: 1px solid rgba({accent_rgb}, 0.14); border-radius: 14px; padding: 12px 16px; box-shadow: none;
    transition: border-color 120ms ease, background-color 120ms ease; }}
button.variant-card:hover {{ border-color: rgba({accent_rgb}, 0.40); }}
button.variant-card:checked {{ background-color: rgba({accent_rgb}, 0.16); border-color: {accent}; }}
.variant-kind {{ font-size: 15px; font-weight: 700; }}
.variant-pkg {{ font-family: monospace; font-size: 12px; color: {fg_dim}; }}
.variant-badge {{ background-color: rgba({accent_rgb}, 0.12); border-radius: 22px; padding: 8px; color: {accent}; }}
button.variant-card:checked .variant-badge {{ background-color: {accent}; color: {on_accent}; }}
.variant-num {{ font-size: 13px; font-weight: 700; }}
.card.hero.warn-hero {{ background-image: linear-gradient(120deg, rgba(240, 180, 41, 0.22), {bg_raised} 70%);
                        border-color: rgba(240, 180, 41, 0.35); }}
.card.gd-card {{ padding: 14px 16px; }}
button.chip.chip-update.chip-on {{ background-color: {warn}; color: #1a1200; border-color: {warn}; }}
button.src-pick {{ background-image: none; background-color: rgba({accent_rgb}, 0.06); border-radius: 8px;
                   border: 1px solid rgba({accent_rgb}, 0.14); padding: 2px 8px; box-shadow: none;
                   transition: border-color 120ms ease, background-color 120ms ease; }}
button.src-pick:hover {{ border-color: rgba({accent_rgb}, 0.45); }}
button.src-pick.src-pick-on {{ background-color: rgba({accent_rgb}, 0.18); border-color: {accent}; }}
.src-pick-text {{ font-size: 12px; font-weight: 700; }}
.meter-value {{ font-size: 24px; font-weight: 800; }}
.meter-card {{ padding-bottom: 8px; }}
.meter-value-pair {{ font-size: 19px; font-weight: 800; }}
button.src-option {{ background-image: none; background-color: {bg_alt}; color: {fg};
                     border: 2px solid rgba({accent_rgb}, 0.10); border-radius: 16px; padding: 14px 16px;
                     box-shadow: none; transition: border-color 120ms ease, background-color 120ms ease; }}
button.src-option:hover {{ border-color: rgba({accent_rgb}, 0.45); }}
button.src-option:checked {{ border-color: {accent}; background-color: rgba({accent_rgb}, 0.10);
                             box-shadow: 0 0 14px rgba({accent_rgb}, 0.30); }}
.src-head {{ font-size: 16px; font-weight: 800; }}
.src-tag {{ color: {fg_dim}; font-size: 10px; font-weight: 800; padding: 2px 8px; border-radius: 999px;
           background-color: rgba(255, 255, 255, 0.06); }}
.src-tag.src-tag-on {{ color: {on_accent}; background-color: {accent}; }}
.src-tag.src-tag-warn {{ color: #1a1200; background-color: {warn}; }}
.mark-ok {{ color: {accent}; }}
.upd-strip-big {{ font-size: 24px; font-weight: 800; }}
.upd-strip {{ padding: 10px 12px; }}
.mic-pill {{ border-radius: 10px; padding: 5px 9px; background-color: rgba(255, 255, 255, 0.04);
             border: 1px solid rgba(255, 255, 255, 0.06); }}
.mic-pill-on {{ background-color: rgba({accent_rgb}, 0.10); border-color: rgba({accent_rgb}, 0.28); }}
.mic-pill-name {{ font-size: 13px; font-weight: 600; }}
.temp-sep {{ margin-top: 4px; margin-bottom: 4px; opacity: 0.5; }}
.temp-val {{ font-weight: 700; font-size: 14px; }}
.temp-cool {{ color: {accent}; }}
.temp-warm {{ color: {warn}; }}
.temp-hot {{ color: {danger}; }}
.warn-text {{ color: {warn}; }}
.ok-text {{ color: {accent}; }}
/* System > GRUB: rows moved by dragging (user 12-16) - the drop line is a shadow, so nothing re-lays out */
.grub-row {{ background-color: rgba({accent_rgb}, 0.04); border-radius: 10px; padding: 6px 10px; }}
.grub-lifted .grub-row {{ background-color: {bg_raised};
    box-shadow: inset 0 0 0 2px rgba({accent_rgb}, 0.85), 0 10px 22px rgba(0, 0, 0, 0.5); }}
.grub-handle {{ color: rgba({accent_rgb}, 0.7); font-size: 18px; }}
button.widget-pick {{ padding: 14px; border-radius: 16px; background-color: rgba(255, 255, 255, 0.03);
                      border: 2px solid rgba(255, 255, 255, 0.06); }}
button.widget-pick-on {{ border-color: {accent}; background-color: rgba({accent_rgb}, 0.07); }}
.widget-pick-tick {{ color: {accent}; font-weight: 800; font-size: 18px; }}
.place-screen {{ padding: 8px; border-radius: 12px; background-color: rgba(255, 255, 255, 0.03);
                 border: 2px solid rgba(255, 255, 255, 0.10); }}
button.place-spot {{ border-radius: 7px; min-height: 0; padding: 0; background-color: rgba(255, 255, 255, 0.06);
                     border: 1px solid rgba(255, 255, 255, 0.08); }}
button.place-spot-on {{ background-color: {accent}; border-color: {accent}; }}
button.card-action {{ padding: 3px 10px; min-height: 0; font-size: 12px; }}
button.card-action-icon {{ padding: 2px 6px; min-width: 0; }}
.upd-when {{ font-size: 12px; opacity: 0.8; }}
.upd-strip-flat {{ padding: 12px 16px; }}
.upd-strip-mid {{ font-size: 18px; font-weight: 800; }}
.upd-strip-mid.warn {{ color: {warn}; }}
.upd-strip-mid.ok {{ color: {accent}; }}
.upd-strip-big.warn {{ color: {warn}; }}
.upd-strip-big.ok {{ color: {accent}; }}
.upd-tile {{ background-color: rgba(255, 255, 255, 0.04); border-radius: 12px; padding: 8px 12px;
            border: 1px solid rgba({accent_rgb}, 0.10); }}
.upd-tile-num {{ font-size: 18px; font-weight: 800; }}
.mono {{ font-family: monospace; font-size: 12px; }}
.hist-chip {{ color: {accent}; font-size: 12px; font-weight: 700; padding: 3px 10px; border-radius: 999px;
             background-color: rgba({accent_rgb}, 0.12); }}
.mark-no {{ color: {danger}; }}
button.top-pill {{ background-image: none; background-color: {bg_alt}; color: {fg};
                  border: 1px solid rgba({accent_rgb}, 0.35); border-radius: 999px; padding: 9px 20px 9px 15px;
                  box-shadow: 0 8px 22px rgba(0, 0, 0, 0.45);
                  transition: border-color 140ms ease-out, background-color 140ms ease-out; }}
button.top-pill label {{ font-weight: 700; }}
button.top-pill image {{ color: {accent}; }}
button.top-pill:hover {{ border-color: {accent}; background-color: {bg_raised}; }}
button.big-action {{ padding: 10px 26px; font-size: 15px; font-weight: 800; border-radius: 12px; }}
list.iso-list {{ background-color: transparent; }}
list.iso-list row {{ background-color: {bg_alt}; border: 2px solid rgba({accent_rgb}, 0.10); border-radius: 14px;
                     margin-bottom: 8px; padding: 4px 6px; transition: border-color 120ms ease; }}
list.iso-list row:hover {{ border-color: rgba({accent_rgb}, 0.45); }}
list.iso-list row:selected {{ background-color: rgba({accent_rgb}, 0.12); border-color: {accent}; }}
list.iso-list row:selected label {{ color: {fg}; }}
list.iso-list row:selected label.card-note {{ color: {fg_dim}; }}
.iso-icon {{ color: {accent}; }}
.danger-box {{ background-color: rgba(229, 83, 75, 0.12); border: 1px solid rgba(229, 83, 75, 0.45);
              border-radius: 12px; padding: 12px 16px; }}
.danger-box image {{ color: {danger}; }}
.danger-text {{ color: {fg}; font-size: 14px; }}
.stick-info {{ background-color: {bg_alt}; border-radius: 12px; padding: 12px 16px; }}
.stick-mark {{ font-weight: 800; font-size: 14px; }}
.stick-ok {{ color: {accent}; }}
.stick-bad {{ color: {danger}; }}
.stick-wait {{ color: {warn}; }}
.stick-plain {{ color: {fg_dim}; }}
.check-verdict {{ font-size: 22px; font-weight: 900; min-width: 40px; min-height: 40px; border-radius: 999px; }}
.check-good {{ color: {on_accent}; background-color: {accent}; }}
.check-bad {{ color: #1a0503; background-color: {danger}; }}
.check-line {{ font-family: monospace; font-size: 12px; }}
scale trough {{ background-image: none; background-color: rgba({accent_rgb}, 0.15); border: none; min-height: 6px;
                border-radius: 999px; }}
scale highlight {{ background-image: none; background-color: {accent}; border: none; border-radius: 999px; }}
scale slider {{ background-image: none; background-color: {fg}; border: 2px solid {accent}; border-radius: 999px;
                min-width: 16px; min-height: 16px; box-shadow: none; }}
scale value {{ color: {fg_dim}; }}
scale:disabled, switch:disabled {{ opacity: 0.35; }}
popover.rig-pop {{ background-color: {bg_raised}; border: 1px solid rgba({accent_rgb}, 0.35); border-radius: 14px;
                   box-shadow: 0 8px 28px rgba(0, 0, 0, 0.55); padding: 0; }}
.rig-pop-title {{ font-size: 16px; font-weight: 800; }}
.rig-tile-title {{ color: {fg}; font-size: 13px; font-weight: 600; }}
.rig-tile {{ background-color: rgba(0, 0, 0, 0.25); border-radius: 10px; padding: 4px; }}
popover.rig-pop combobox button {{ background-image: none; background-color: rgba({accent_rgb}, 0.08); color: {fg};
                   border: 1px solid rgba({accent_rgb}, 0.25); border-radius: 8px; padding: 2px 8px; box-shadow: none; }}
popover.rig-pop combobox button:hover {{ background-color: rgba({accent_rgb}, 0.16); }}
button.chip.chip-danger {{ color: {danger}; border-color: rgba(229, 83, 75, 0.45); }}
button.chip.chip-danger:hover {{ background-color: rgba(229, 83, 75, 0.15); }}
menubutton.rig-drop, button.rig-drop {{ background-image: none; background-color: rgba({accent_rgb}, 0.08);
                   color: {fg}; border: 1px solid rgba({accent_rgb}, 0.25); border-radius: 8px; padding: 3px 8px;
                   box-shadow: none; }}
button.rig-drop:hover, button.rig-drop:checked {{ background-color: rgba({accent_rgb}, 0.18); }}
button.rig-menu-item {{ background-image: none; background-color: transparent; color: {fg}; border: none;
                   box-shadow: none; border-radius: 8px; padding: 6px 12px; }}
button.rig-menu-item:hover {{ background-color: rgba({accent_rgb}, 0.14); }}
button.rig-menu-item.rig-menu-on {{ color: {accent}; font-weight: 700; }}
button.chip.rig-step {{ font-size: 16px; font-weight: 700; min-width: 34px; padding: 2px 8px; }}
button.chip.rig-add {{ padding: 6px 12px; }}
.rig-key {{ background-color: rgba(255, 255, 255, 0.08); border: 1px solid rgba(255, 255, 255, 0.22);
            border-bottom-width: 3px; border-radius: 7px; padding: 2px 7px; font-weight: 700; font-size: 13px; }}
.rig-key.rig-key-off {{ color: {fg_dim}; border-color: rgba(255, 255, 255, 0.10); }}
.rig-key-plus {{ color: {fg_dim}; font-weight: 700; }}
.rig-key-times {{ color: {accent}; font-weight: 800; }}
/* System -> Reinstall */
.rs-num {{ background-color: {accent}; color: {on_accent}; border-radius: 999px; font-weight: 800; font-size: 15px;
           padding: 0; }}
button.po-choice.rs-choice {{ padding: 26px 20px; }}
button.rs-prog {{ background-image: none; background-color: {bg_alt}; border: 1px solid rgba({accent_rgb}, 0.12);
                  border-radius: 12px; padding: 8px 12px; box-shadow: none; }}
button.rs-prog:hover {{ border-color: rgba({accent_rgb}, 0.45); }}
button.rs-prog:checked {{ background-color: rgba({accent_rgb}, 0.12); border-color: {accent}; color: {fg}; }}
button.rs-drawer {{ background: none; border: none; box-shadow: none; padding: 0; }}
button.rs-drawer:hover label {{ color: {accent}; }}
button.rs-big {{ font-size: 16px; padding: 10px 26px; }}
.rs-pct {{ font-size: 22px; font-weight: 800; color: {accent}; }}
progressbar.rs-bar trough, progressbar.rs-bar progress {{ min-height: 14px; border-radius: 7px; }}
.rs-tick {{ color: {accent}; font-weight: 800; font-size: 15px; }}
.rs-row {{ padding: 6px 0; }}
.rs-size {{ color: {accent}; font-weight: 700; font-size: 12px; }}
.rs-warn {{ color: {warn}; }}
button.chip.rs-step.rs-step-done {{ border-color: {accent}; color: {accent}; }}
.card.rs-ours {{ border: 1px solid rgba({accent_rgb}, 0.45); }}
button.rig-keys {{ background-image: none; background-color: transparent; border: 1px dashed transparent;
                   border-radius: 10px; padding: 3px 5px; box-shadow: none; }}
button.rig-keys:hover {{ border-color: rgba({accent_rgb}, 0.6); background-color: rgba({accent_rgb}, 0.06); }}
.rig-role {{ background-color: rgba(255, 255, 255, 0.03); border: 1px solid rgba({accent_rgb}, 0.12);
             border-radius: 14px; padding: 14px 16px; }}
.rig-role.rig-role-on {{ border-color: rgba({accent_rgb}, 0.55); background-color: rgba({accent_rgb}, 0.07); }}
.rig-off {{ color: {fg_dim}; font-size: 12px; font-weight: 600; }}
button.chip.rig-small {{ font-size: 12px; padding: 2px 10px; }}
.rig-where {{ color: {accent}; font-size: 12px; font-weight: 700; }}
button.rig-tilebtn {{ background-image: none; background-color: transparent; border: none; box-shadow: none;
                      padding: 0; border-radius: 14px; }}
button.rig-tilebtn:hover .rig-role {{ border-color: rgba({accent_rgb}, 0.45); }}
button.rig-tilebtn:disabled .rig-role {{ opacity: 1; }}
.rig-picked {{ background-color: rgba({accent_rgb}, 0.08); border-radius: 12px; padding: 8px 10px; }}
.plan-card {{ border: 1px solid rgba({accent_rgb}, 0.45); background-color: rgba({accent_rgb}, 0.07); }}
.rig-count {{ color: {accent}; font-size: 14px; font-weight: 700; }}
.rig-field {{ color: {fg_dim}; font-size: 13px; font-weight: 600; }}
.rig-mock-card {{ padding: 18px 20px 20px 20px; }}
.snap-selbar {{ background-color: rgba({accent_rgb}, 0.08); border: 1px solid rgba({accent_rgb}, 0.30);
                border-radius: 12px; padding: 6px 10px; }}
.gauge-card {{ padding: 20px 24px 20px 10px; }}
.gauge-title {{ color: {accent}; font-size: 17px; font-weight: 800; }}
.stat-cell {{ background-color: rgba(255, 255, 255, 0.035); border-radius: 10px; padding: 9px 14px;
             border-left: 3px solid rgba(255, 255, 255, 0.12); }}
.stat-hint {{ padding: 0 4px; margin-top: -4px; }}
.stat-cell.stat-ok {{ border-left-color: {accent}; }}
.stat-cell.stat-warn {{ border-left-color: {warn}; }}
.stat-cell.stat-hot {{ border-left-color: {danger}; }}
.stat-cap {{ font-size: 10px; }}
.stat-val {{ font-size: 18px; font-weight: 700; }}
.stat-val.stat-val-long {{ font-size: 14px; padding: 2px 0; }}
.stat-ok .stat-val {{ color: {accent}; }}
.stat-warn .stat-val {{ color: {warn}; }}
.stat-hot .stat-val {{ color: {danger}; }}
.ship-tile {{ padding-top: 18px; padding-bottom: 18px; }}
button.status-card {{ padding: 14px 16px; }}
button.status-card.status-warn {{ border-color: rgba(240, 180, 41, 0.55); }}
.status-arrow {{ color: {accent}; font-size: 18px; font-weight: 800; }}
levelbar.used-bar.used-bar-full trough block.filled {{ background-color: {warn}; }}
button.hub-cat-card {{ background-image: linear-gradient(120deg, {bg_raised}, rgba({accent_rgb}, 0.20));
  border-color: rgba({accent_rgb}, 0.45); }}
.card.hub-card {{ padding: 20px; background-image: linear-gradient(110deg, {bg_raised}, rgba({accent_rgb}, 0.16));
                  border: 1px solid rgba({accent_rgb}, 0.35); box-shadow: 0 0 18px rgba({accent_rgb}, 0.12); }}
.hub-title {{ font-size: 30px; font-weight: 800; }}
.hub-tag {{ color: {accent}; font-size: 10px; font-weight: 800; padding: 3px 10px;
            border-radius: 999px; background-color: rgba({accent_rgb}, 0.14); border: 1px solid rgba({accent_rgb}, 0.45); }}
.hub-point {{ color: {fg}; font-size: 14px; font-weight: 500; }}
.hub-tick {{ color: {accent}; font-size: 14px; font-weight: 800; }}
.hub-line {{ font-size: 17px; font-weight: 600; }}
window.notes-window {{ background-color: {bg}; border: 1px solid rgba({accent_rgb}, 0.35); }}
.notes-head {{ padding: 18px 24px; border-bottom: 1px solid rgba({accent_rgb}, 0.15); }}
.notes-side {{ background-color: {bg_alt}; border-right: 1px solid rgba({accent_rgb}, 0.12); }}
.notes-side list {{ background: transparent; }}
.notes-side row {{ padding: 10px 16px; border-radius: 10px; margin: 2px 8px; background: transparent; }}
.notes-side row:selected {{ background-color: rgba({accent_rgb}, 0.18); }}
.notes-main {{ padding: 20px 26px; }}
/* Drives (user 12-17): the tool windows' big badge, picking tiles, the boot stick button */
.tool-badge {{ background-color: rgba({accent_rgb}, 0.16); border-radius: 999px; padding: 16px; color: {accent};
    border: 1.5px solid rgba({accent_rgb}, 0.45); }}
.tool-badge.tool-badge-danger {{ background-color: rgba(229, 83, 75, 0.14); color: {danger}; border-color: rgba(229, 83, 75, 0.5); }}
.tool-badge.tool-badge-warn {{ background-color: rgba(240, 180, 41, 0.14); color: {warn}; border-color: rgba(240, 180, 41, 0.5); }}
.tool-hero {{ padding: 26px 28px 20px 28px; background-image: linear-gradient(120deg, rgba({accent_rgb}, 0.16), {bg} 65%);
    border-bottom: 1px solid rgba({accent_rgb}, 0.15); }}
.tool-hero.tool-hero-danger {{ background-image: linear-gradient(120deg, rgba(229, 83, 75, 0.18), {bg} 65%); }}
.tool-step {{ color: {accent}; font-size: 12px; font-weight: 800; letter-spacing: 1px; }}
button.tool-pick {{ background-image: none; background-color: {bg_raised}; border-radius: 14px; padding: 12px 16px;
    border: 1.5px solid rgba(255, 255, 255, 0.06); box-shadow: none; }}
button.tool-pick:hover {{ border-color: rgba({accent_rgb}, 0.45); }}
button.tool-pick.tool-pick-on {{ border-color: {accent}; background-color: rgba({accent_rgb}, 0.12); }}
button.tool-pick:disabled {{ opacity: 0.45; }}
.tool-result-icon {{ color: {accent}; }}
.tool-result-icon.tool-result-bad {{ color: {danger}; }}
.tool-big {{ font-size: 20px; font-weight: 800; }}
.dd-hot {{ color: {danger}; }}
button.stick-button {{ background-image: none; background-color: rgba({accent_rgb}, 0.10); border-radius: 999px;
    border: 1.5px solid rgba({accent_rgb}, 0.6); padding: 6px 16px 6px 12px; color: {fg}; }}
button.stick-button:hover {{ background-color: rgba({accent_rgb}, 0.20); }}
button.stick-button image {{ color: {accent}; }}
button.tool-tile {{ background-image: none; background-color: {bg_raised}; border-radius: 18px; padding: 16px 18px;
    border: 1.5px solid rgba(255, 255, 255, 0.05); box-shadow: none; }}
button.tool-tile:hover {{ border-color: rgba({accent_rgb}, 0.5); background-color: rgba({accent_rgb}, 0.07); }}
button.tool-tile image {{ color: {accent}; }}
button.tool-tile.tool-tile-danger image {{ color: {danger}; }}
.notes-text {{ font-size: 14px; }}
.notes-pill {{ background-color: {accent}; color: {on_accent}; border-radius: 999px; padding: 1px 7px;
               font-size: 10px; font-weight: 800; }}
.notes-pill.dim {{ background-color: rgba({accent_rgb}, 0.18); color: {accent}; }}
.notes-pill.new {{ background-color: {warn}; color: #1a1200; }}
.section-title {{ font-size: 19px; font-weight: 800; }}
button.app-card {{ background-image: none; background-color: {bg_raised}; border-radius: 16px; padding: 12px 14px;
                   border: 1px solid rgba({accent_rgb}, 0.10); box-shadow: none; text-shadow: none;
                   transition: background-color 120ms ease, border-color 120ms ease; }}
button.app-card:hover {{ background-color: #143a3c; border-color: rgba({accent_rgb}, 0.35); }}
.app-name {{ font-size: 15px; font-weight: 700; }}
.app-summary {{ color: {fg_dim}; font-size: 13px; }}
.app-state {{ font-size: 12px; font-weight: 700; }}
.app-desc {{ font-size: 14px; }}
.card-value-sm {{ font-size: 14px; font-weight: 600; }}
.src-badge {{ border-radius: 6px; padding: 1px 7px; font-size: 11px; font-weight: 700; }}
.src-pacman {{ background-color: rgba(23, 147, 209, 0.20); color: #6cc4f0; }}
.src-flatpak {{ background-color: rgba(74, 144, 217, 0.14); color: #a9c8f0; }}
.src-aur {{ background-color: rgba(240, 180, 41, 0.16); color: #f0c35a; }}
.src-github {{ background-color: rgba(234, 246, 243, 0.12); color: {fg}; }}
.src-installed {{ background-color: {accent}; color: {on_accent}; }}
radiobutton {{ padding: 6px 0; }}
radiobutton radio {{ -gtk-icon-source: none; background-image: none; background-color: transparent;
                      border: 2px solid {fg_dim}; border-radius: 50%; min-width: 14px; min-height: 14px;
                      box-shadow: none; }}
radiobutton radio:checked {{ border-color: {accent}; box-shadow: inset 0 0 0 3px {bg_raised};
                              background-color: {accent}; }}
*:link, button.link label {{ color: {accent}; }}

/* Performance, every window (PlunderHub's rules; the self-test's "performance:" steps check them): the theme
   lightens an icon under the pointer - GTK3 throws the icon away and lays the WHOLE window out again at every
   hover of a button or row with an icon; the same with hover text / icon shadows and fading text colours.
   Only surfaces fade; disabled icons stay dimmed; a rule of our own naming its transition still wins. */
image {{ -gtk-icon-effect: none; }}
image:disabled {{ -gtk-icon-effect: dim; }}
button, button * {{ text-shadow: none; -gtk-icon-shadow: none; }}
button, row, flowboxchild, modelbutton {{ transition-property: background-color, border-color; }}

/* PlunderHub's glowing accent bars: every scrollbar and progress bar in the app */
scrollbar {{ background-color: transparent; background-image: none; border: none; transition: none; }}
scrollbar.vertical trough {{ background-color: rgba({accent_rgb}, 0.12); border-radius: 999px;
                             min-width: 10px; margin: 10px 6px; border: none; }}
scrollbar.vertical slider {{ background-image: linear-gradient(to bottom, {accent}, rgba({accent_rgb}, 0.75));
                             border: none; border-radius: 999px; min-width: 10px; min-height: 48px; margin: 0;
                             box-shadow: 0 0 8px rgba({accent_rgb}, 0.55); }}
scrollbar.vertical slider:hover {{ background-image: linear-gradient(to bottom, {accent}, {accent}); }}
scrollbar.vertical slider:active {{ box-shadow: 0 0 12px rgba({accent_rgb}, 0.8); }}
scrollbar.horizontal trough {{ background-color: rgba({accent_rgb}, 0.12); border-radius: 999px;
                               min-height: 10px; margin: 6px 10px; border: none; }}
scrollbar.horizontal slider {{ background-image: linear-gradient(to right, {accent}, rgba({accent_rgb}, 0.75));
                               border: none; border-radius: 999px; min-height: 10px; min-width: 48px; margin: 0;
                               box-shadow: 0 0 8px rgba({accent_rgb}, 0.55); }}
/* the sidebar's scrollbar: quiet - thin, no glow, no trough; a little brighter held (like PlunderHub's) */
scrolledwindow.side-scroll scrollbar.vertical trough {{ background-color: transparent; min-width: 4px;
                                                       margin: 6px 3px; }}
scrolledwindow.side-scroll scrollbar.vertical slider {{ background-image: none;
                                                       background-color: rgba({accent_rgb}, 0.28); min-width: 4px;
                                                       min-height: 32px; margin: 0; box-shadow: none; }}
scrolledwindow.side-scroll scrollbar.vertical slider:hover,
scrolledwindow.side-scroll scrollbar.vertical slider:active {{ background-image: none;
                                                              background-color: rgba({accent_rgb}, 0.5);
                                                              box-shadow: none; }}
/* the job bar's progress may get narrow on a small screen / big scale (GTK's least is 150 px; user 12-10) */
progressbar.horizontal trough, progressbar.horizontal progress {{ min-width: 40px; }}
progressbar trough {{ background-color: {bg_raised}; background-image: none; border: none; box-shadow: none;
                      border-radius: 999px; min-height: 12px; }}
progressbar progress {{ background-image: linear-gradient(to right, {accent}, {accent_hover}); border: none;
                        border-radius: 999px; min-height: 12px; box-shadow: 0 0 8px rgba({accent_rgb}, 0.55); }}

/* user 12-06 (idea 4): every spinner is a ship's wheel turning - same GTK spinner, so start/stop and the
   hidden-page quieting stay as they are */
@keyframes pg-wheel {{ to {{ -gtk-icon-transform: rotate(1turn); }} }}
spinner {{ -gtk-icon-source: url("{spinner_svg}"); color: {accent}; opacity: 0; }}
spinner:checked {{ opacity: 1; animation: pg-wheel 1.8s linear infinite; }}

/* user 12-06 (idea 6): toasts */
.toast {{ background-color: rgba(11, 36, 38, 0.97); border: 1px solid rgba({accent_rgb}, 0.35);
          border-radius: 999px; padding: 6px 8px 6px 16px; box-shadow: 0 6px 18px rgba(0, 0, 0, 0.45); }}
.toast label {{ font-weight: 600; }}
.toast-icon {{ color: {accent}; }}
.toast-warn {{ border-color: rgba(240, 180, 41, 0.45); }}
.toast-warn .toast-icon {{ color: {warn}; }}
button.toast-action {{ background-image: none; background-color: rgba({accent_rgb}, 0.16); color: {accent};
                       border: none; box-shadow: none; border-radius: 999px; padding: 2px 12px; font-weight: 700; }}
button.toast-action:hover {{ background-color: rgba({accent_rgb}, 0.26); }}
button.toast-close {{ background-image: none; background-color: transparent; border: none; box-shadow: none;
                      border-radius: 999px; padding: 2px; min-width: 24px; min-height: 24px; color: {fg_dim}; }}
button.toast-close:hover {{ background-color: rgba({accent_rgb}, 0.14); }}

scale.tune-scale {{ padding-left: 0; padding-right: 0; margin-left: 0; margin-right: 0; }}
button.lang-tile {{ padding: 10px 14px; font-weight: 600; min-width: 150px; }}

/* user 12-06 (idea 3): all-good empty states */
.all-good {{ padding: 26px 20px 30px 20px; }}
.all-good-title {{ font-size: 19px; font-weight: 800; }}
.all-good-line {{ color: {fg_dim}; font-size: 14px; }}
.good-row {{ padding: 4px 2px; }}
.good-row-text {{ color: {fg}; font-size: 14px; font-weight: 600; }}

/* user 12-06 (idea 2): Deck's storm hero */
.deck-storm {{ padding: 30px 30px 26px 30px; }}
.deck-storm .hero-title {{ font-size: 28px; }}
.deck-storm-line {{ font-size: 15px; }}
.storm-chip {{ background-color: rgba(7, 26, 27, 0.62); border: 1px solid rgba({accent_rgb}, 0.30);
               border-radius: 999px; padding: 4px 12px; font-size: 13px; font-weight: 600; }}
.storm-chip-warn {{ border-color: rgba(240, 180, 41, 0.55); color: {warn}; }}
button.storm-chip-btn {{ padding: 4px 12px; min-height: 0; min-width: 0; }}
button.storm-chip-btn:hover {{ background-color: rgba(7, 26, 27, 0.88); border-color: rgba({accent_rgb}, 0.70); }}
"""


# Letter spacing for the small capital tags. NOT in the CSS: GTK3 makes a label with CSS letter-spacing and a
# space or hyphen in it ask for TWO lines' height (a two-word card title pushed its card's text down). Set as a Pango
# attribute instead - same look, one line's height. Every label gets it when it is realized.
SPACED = {"side-group": 1.5, "src-tag": 1.0, "gauge-title": 2.0, "card-title": 1.0, "side-soon": 1.0, "news-tag": 1.0, "hub-tag": 1.5}


def _space_letters(hint, *_a) -> bool:
    lbl = hint[0] if isinstance(hint, (list, tuple)) else hint
    try:
        ctx = lbl.get_style_context()
        px = next((v for c, v in SPACED.items() if ctx.has_class(c)), None)
        if px is not None and not getattr(lbl, "_pg_spaced", False):
            lbl._pg_spaced = True
            attrs = lbl.get_attributes() or Pango.AttrList()
            attrs.insert(Pango.attr_letter_spacing_new(int(px * Pango.SCALE)))
            lbl.set_attributes(attrs)
            # GTK3 measures a letter-spaced label as if it broke at a space or hyphen (two lines high: a
            # card's text jumped down, Arch news rows shrank after a moment). These are short one-line tags:
            # no-break space / no-break hyphen look the same and can't break. (Pango allow_breaks=false and
            # spare width did not help.)
            if not getattr(lbl, "_pg_breaks", False):       # a number tile's caption may take two lines
                _nobreak(lbl)
                lbl.connect("notify::label", _nobreak)
    except Exception:
        pass
    return True


def _combo_below(combo, *_a) -> bool:
    try:
        if combo.get_wrap_width() == 0 and not combo.get_has_entry():
            combo.set_wrap_width(1)
    except Exception:          # noqa: BLE001 - a look fix never stops a window
        pass
    return True


def _no_wheel_pick(w, *_a) -> bool:
    """A drop-down list / number box never changes with the mouse wheel (user 12-17: scrolling the page over one
    changed a setting): the wheel scrolls the page around it instead."""
    if not getattr(w, "_pg_nowheel", False):
        w._pg_nowheel = True
        w.connect("scroll-event", _wheel_to_page)
    return True


def _wheel_to_page(w, ev) -> bool:
    """GTK's own handler (the next value) never runs; the page around it scrolls by GTK's own wheel step."""
    GObject.signal_stop_emission_by_name(w, "scroll-event")
    sw = w.get_ancestor(Gtk.ScrolledWindow)
    if sw is None:
        return True
    adj = sw.get_vadjustment()
    ok, direction = ev.get_scroll_direction()
    if ok and direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.DOWN):
        dy = -1.0 if direction == Gdk.ScrollDirection.UP else 1.0
    else:
        ok, _dx, dy = ev.get_scroll_deltas()
        if not ok:
            return True
    step = adj.get_page_size() ** (2.0 / 3.0)                 # what GtkScrolledWindow scrolls per notch
    adj.set_value(max(adj.get_lower(), min(adj.get_upper() - adj.get_page_size(), adj.get_value() + dy * step)))
    return True


def _nobreak(lbl, *_a) -> None:
    if lbl.get_use_markup():
        return
    t = lbl.get_label()
    fixed = t.replace(" ", "\u00a0").replace("-", "\u2011")
    if fixed != t:
        lbl.set_property("label", fixed)        # not set_label: the label keeps its own English (i18n.switch)


BASE_PT = 10.0                   # every size below is drawn for a 10 pt system font (KDE's own default)


def brand_px() -> float:
    """The sidebar name's size exactly as PlunderHub draws its own (user 12-03: logo, name and BETA must look
    the same): PlunderHub's text is the system font at its default 'Large' (145 %), the name 120 % of that."""
    return BASE_PT * 96 / 72 * 1.45 * 1.2


def _quiet_hidden_spinners() -> None:
    """A Gtk.Spinner spins while its page is out of sight too (GTK3 runs a widget's CSS animation as long as
    it is shown - mapped, realized or not): Programs' "Reading the program lists…", never on screen once the
    lists were in, woke the whole window 60 times a second on every page (self-test perf step, 12-05).
    So a spinner turns only while on screen: start() out of sight waits for it to show, it stops when it
    goes out of sight and goes on when it is back; stop() is always at once."""
    if getattr(Gtk.Spinner, "_pg_quiet", False):
        return
    Gtk.Spinner._pg_quiet = True
    real_start, real_stop = Gtk.Spinner.start, Gtk.Spinner.stop

    def hook(sp):
        if not getattr(sp, "_pg_hooked", False):
            sp._pg_hooked = True
            # the wheel is drawn to the spinner's whole box: a row's full height (FILL) squeezed it into an
            # oval while it turned (user 12-10, Look's Login screen card) - its own square, centred
            if sp.get_valign() == Gtk.Align.FILL:
                sp.set_valign(Gtk.Align.CENTER)
            if sp.get_halign() == Gtk.Align.FILL:
                sp.set_halign(Gtk.Align.CENTER)
            sp.connect("map", lambda w: real_start(w) if getattr(w, "_pg_want", False) else None)
            sp.connect("unmap", lambda w: real_stop(w))

    def start(sp):
        sp._pg_want = True
        hook(sp)
        if sp.get_mapped():
            real_start(sp)

    def stop(sp):
        sp._pg_want = False
        hook(sp)
        real_stop(sp)

    Gtk.Spinner.start, Gtk.Spinner.stop = start, stop


_provider = None


# Settings > General > Text size (user 12-06, like PlunderHub's): every size in the CSS times this, 100 = as drawn
TEXT_SCALES = [(85, "Smallest"), (92, "Smaller"), (100, "Normal"), (110, "Large"), (120, "Larger"),
               (135, "Big"), (150, "Biggest")]


def stat_caption(lbl: Gtk.Label) -> Gtk.Label:
    """A number tile's small caption: two lines when its words need them. On one line four of them side by side made
    the window wider than a laptop's screen in Spanish / Portuguese (1480 px, 12-07)."""
    lbl._pg_breaks = True
    lbl.set_single_line_mode(False)
    lbl.set_ellipsize(Pango.EllipsizeMode.NONE)
    lbl.set_line_wrap(True)
    lbl.set_line_wrap_mode(Pango.WrapMode.WORD)
    lbl.set_yalign(0.0)
    return lbl


def system_scale() -> int:
    """The Text size that goes with the desktop's own font size: 10 pt = 100 %, the nearest step above that."""
    gs = Gtk.Settings.get_default()
    if gs is None:
        return 100
    pt = BASE_PT
    try:
        pt = float((gs.get_property("gtk-font-name") or "").strip().rsplit(" ", 1)[-1])
    except ValueError:
        pass                                            # a font name without a size
    dpi = gs.get_property("gtk-xft-dpi") / 1024         # bigger too with a text scaling factor; -1: not known
    if dpi <= 0:
        dpi = 96.0
    narrow = False
    try:
        mon = Gdk.Display.get_default().get_primary_monitor() or Gdk.Display.get_default().get_monitor(0)
        factor = mon.get_scale_factor()
        if factor > 1 and dpi >= 96 * factor:           # X11: the screen's scale is in the DPI too
            dpi /= factor
        narrow = mon.get_workarea().width < 1000        # the window's least width at 150 % is ~900 px
    except (AttributeError, TypeError):
        pass
    want = pt / BASE_PT * dpi / 96 * 100
    if want < 115:                                      # 9-11 pt: the usual defaults, drawn as designed
        return 100
    steps = [p for p, _n in TEXT_SCALES if 100 <= p <= (120 if narrow else 150)]
    return min(steps, key=lambda p: abs(p - want))


def text_scale() -> int:
    """The size picked in Settings; until one is picked, what the desktop's font size asks for."""
    import os
    from plundergear import settings
    v = int(os.environ.get("PLUNDERGEAR_TEXT_SCALE") or settings.get("text_scale") or 0)   # env: dev aid
    return v if v in [p for p, _n in TEXT_SCALES] else system_scale()


def _css_text(scale: int) -> str:
    css = CSS.format(font=FONT_FAMILY, spinner_svg=SPINNER_SVG.as_uri(), brand_px=f"{brand_px():.2f}", pill_px=f"{brand_px() / 1.2 * 0.66:.2f}", **P)
    f = scale / 100.0
    if scale != 100:
        css = re.sub(r"font-size:\s*([0-9.]+)px", lambda m: f"font-size: {float(m.group(1)) * f:.2f}px", css)
    # text with no size of its own: never the system font's size as it is - on a desktop with big letters it was
    # huge next to the sizes above, and Text size made it bigger once more (user 12-14). One factor for all.
    return css + "\nwindow, .background, menu, menuitem, tooltip {{ font-size: {:.2f}px; }}\n".format(
        BASE_PT * 96 / 72 * f)


_scale_now = 0


def text_scale_now() -> int:
    """The text size in use, for texts drawn by hand (no settings file read in draw code)."""
    return _scale_now or 100


def _system_font_changed(*_a) -> None:
    if text_scale() != _scale_now:
        set_text_scale(text_scale())


def set_text_scale(scale: int) -> None:
    """A new text size at once (the CSS swapped; every window lays itself out again)."""
    global _provider, _scale_now
    _scale_now = scale
    screen = Gdk.Screen.get_default()
    provider = Gtk.CssProvider()
    provider.load_from_data(_css_text(scale).encode())
    Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    if _provider is not None:
        Gtk.StyleContext.remove_provider_for_screen(screen, _provider)
    _provider = provider


def load_css() -> None:
    set_text_scale(text_scale())
    # only at realize: a "parent-set" hook got labels still being built inside GTK (a dialog's buttons) and
    # crashed every Gtk.Dialog / file chooser (user 12-02: Reinstall's "Pick the file..." closed the app)
    GObject.add_emission_hook(Gtk.Label, "realize", _space_letters)
    # every drop-down list opens UNDER its button (user 12-17: GTK3 put it over the button, on the picked line, with
    # scroll arrows when that line wasn't the first); a wrap width makes GTK anchor the list below the button
    GObject.add_emission_hook(Gtk.ComboBox, "realize", _combo_below)
    GObject.add_emission_hook(Gtk.ComboBox, "realize", _no_wheel_pick)
    GObject.add_emission_hook(Gtk.SpinButton, "realize", _no_wheel_pick)
    _quiet_hidden_spinners()
    settings = Gtk.Settings.get_default()
    if settings is not None:
        settings.set_property("gtk-application-prefer-dark-theme", True)
        for prop in ("gtk-font-name", "gtk-xft-dpi"):       # the desktop's font size changed while we run
            settings.connect("notify::" + prop, _system_font_changed)
