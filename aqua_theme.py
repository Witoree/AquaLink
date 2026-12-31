"""Aqua day/night palettes and in-place Tk recoloring."""
import json
import os
from pathlib import Path
import tempfile
import tkinter as tk

LIGHT = {
    'sky':'#bcecf1', 'sky_light':'#e8f7f8', 'water':'#008ca0', 'water_dark':'#006f83',
    'lime':'#20b69f', 'lime_dark':'#168575', 'sun':'#ffd68a', 'bg':'#edf5f7',
    'panel':'#fbfeff', 'panel_alt':'#e6f1f4', 'white':'#ffffff', 'line':'#cddfe5',
    'navy':'#173345', 'muted':'#526e7d', 'success':'#238b71', 'danger':'#c3415b',
    'console':'#f0f7f9', 'on_accent':'#ffffff', 'primary':'#008ca0',
    'primary_hover':'#006f83', 'footer':'#e0edf1', 'footer_text':'#506e7c',
    'disabled':'#8fa5ad', 'danger_hover':'#ffe7ec', 'tab':'#e2edf1',
    'glass':'#f4fafb', 'progress_glow':'#73dccb', 'selection':'#c4f1f7',
    'tree_selection':'#bdeaf5', 'console_text':'#3d6171',
    'header_top':'#effcff','header_bottom':'#73cbe4','hill':'#8ac969',
    'wave':'#3ab5ce','wave_glow':'#b0f2f3','bubble':'#ffffff','bubble_glow':'#f3ffff',
    'orb_outer':'#49adc8','orb':'#0697bd','orb_edge':'#80d9e9','orb_shine':'#8cdef0','orb_glow':'#9aefb2',
}
DARK = {
    'sky':'#173d50', 'sky_light':'#1b3c4e', 'water':'#3cc9d5', 'water_dark':'#75dbe3',
    'lime':'#5bd4bc', 'lime_dark':'#369f89', 'sun':'#f5d68c', 'bg':'#0d202d',
    'panel':'#142e3e', 'panel_alt':'#1d3d50', 'white':'#193647', 'line':'#2a4d60',
    'navy':'#edf7fc', 'muted':'#a4becd', 'success':'#72d7b7', 'danger':'#ff9bac',
    'console':'#102736', 'on_accent':'#f7fdff', 'primary':'#087f96',
    'primary_hover':'#0a97ad', 'footer':'#102532', 'footer_text':'#9db8c8',
    'disabled':'#799aab', 'danger_hover':'#513c53', 'tab':'#142c3c',
    'glass':'#183445', 'progress_glow':'#ade8c8', 'selection':'#306b83',
    'tree_selection':'#316f87', 'console_text':'#a6c9d6',
    'header_top':'#113147','header_bottom':'#28607a','hill':'#397b70',
    'wave':'#1c5c76','wave_glow':'#56a1b3','bubble':'#669eaf','bubble_glow':'#9fcbd6',
    'orb_outer':'#32809b','orb':'#126783','orb_edge':'#71baca','orb_shine':'#52a7c0','orb_glow':'#90e3c3',
}

def preferences_path():
    return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'AquaLink' / 'preferences.json'

def load_theme():
    try:
        value = json.loads(preferences_path().read_text(encoding='utf-8')).get('theme')
        return value if value in ('light', 'dark') else 'light'
    except (OSError, ValueError, AttributeError):
        return 'light'

def save_theme(name):
    target = preferences_path()
    temporary = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            settings = json.loads(target.read_text(encoding='utf-8'))
            if not isinstance(settings, dict): settings = {}
        except (OSError, ValueError):
            settings = {}
        settings['theme'] = name
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=target.parent,
                                         prefix='preferences-', suffix='.tmp', delete=False) as file:
            temporary = file.name
            json.dump(settings, file, ensure_ascii=False)
        os.replace(temporary, target)
        temporary = None
        return True
    except OSError:
        return False
    finally:
        if temporary:
            try: os.unlink(temporary)
            except OSError: pass

_OPTIONS = ('background','foreground','activebackground','activeforeground',
            'disabledforeground','disabledbackground','readonlybackground',
            'selectbackground','selectforeground','selectcolor','insertbackground',
            'highlightbackground','highlightcolor')

def color_role(value, option, palette, widget):
    value = str(value).lower()
    if value in ('#8da8b0', '#8fa5ad'):
        return 'disabled'
    # Distinguish the original white surfaces from lettering on colored buttons.
    if value == palette['white'] and option in ('foreground','activeforeground','insertbackground'):
        return 'on_accent'
    if value == palette['navy'] and option == 'background':
        return 'footer'
    if option in ('background','activebackground') and isinstance(widget, tk.Button):
        if value in (palette['water'], palette['water_dark']):
            return 'primary_hover' if option == 'activebackground' else 'primary'
    if value in (palette['water_dark'], palette['water']) and option == 'background':
        return 'primary'
    return next((role for role, color in palette.items() if color.lower() == value), None)

class WidgetPalette:
    def __init__(self, root):
        self.bindings = []
        def visit(widget):
            for option in _OPTIONS:
                try:
                    role = color_role(widget.cget(option), option, LIGHT, widget)
                    if role:
                        self.bindings.append([widget, option, role])
                except tk.TclError:
                    pass
            for child in widget.winfo_children(): visit(child)
        visit(root)

    def apply(self, old, new):
        for binding in self.bindings:
            widget, option, role = binding
            try:
                current = str(widget.cget(option)).lower()
                # Status indicators can change while downloads/conversions run.
                if current != old[role].lower():
                    role = color_role(current, option, old, widget) or role
                    binding[2] = role
                widget.configure(**{option: new[role]})
                if option == 'background' and hasattr(widget, 'normal_bg'):
                    widget.normal_bg = new[role]
                if option == 'activebackground' and hasattr(widget, 'hover_bg'):
                    widget.hover_bg = new[role]
            except tk.TclError:
                pass
