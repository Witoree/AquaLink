"""Aqua day and night palettes, and the saved choice between them."""
import json
import os
from pathlib import Path
import tempfile
from platform_support import app_data_dir

# Every color has a role. Text roles keep at least 4.5:1 over bg, panel and field.
LIGHT = {
    'bg': '#e3f1f7', 'panel': '#f9fdfe', 'field': '#ffffff', 'line': '#a9cbd8',
    'text': '#12313f', 'muted': '#45616e', 'accent': '#00667a', 'disabled': '#78909a',
    'success': '#1d7046', 'danger': '#b02a46', 'selection': '#bfe6f2', 'heading': '#dcedf4',
    'primary_light': '#0f7c92', 'primary': '#00687d', 'primary_deep': '#005a6d',
    'primary_glow': '#35c3cf', 'primary_edge': '#004a5a', 'on_primary': '#ffffff',
    'glass_top': '#ffffff', 'glass': '#eef7fb', 'glass_low': '#d9ebf3', 'glass_glow': '#effafd',
    'glass_edge': '#8fb9c9', 'leaf_light': '#a5dc6c', 'leaf': '#5cb031', 'leaf_deep': '#43911f',
    'sky_top': '#f3fcff', 'sky_low': '#8fd6ec', 'hill': '#8ac969', 'hill_low': '#5fae4a',
    'wave': '#3ab5ce', 'wave_low': '#1489ab', 'glow': '#ffffff',
}
DARK = {
    'bg': '#0c1f2b', 'panel': '#132c3a', 'field': '#0f2431', 'line': '#2f5468',
    'text': '#eaf6fb', 'muted': '#a3bfcd', 'accent': '#79dbe6', 'disabled': '#6f8d9c',
    'success': '#86d9a2', 'danger': '#ff9dad', 'selection': '#1c475a', 'heading': '#1b3b4c',
    'primary_light': '#187f93', 'primary': '#066b80', 'primary_deep': '#045a6c',
    'primary_glow': '#3cc4d0', 'primary_edge': '#54aebd', 'on_primary': '#ffffff',
    'glass_top': '#2b4a5a', 'glass': '#244455', 'glass_low': '#1b3949', 'glass_glow': '#2b5266',
    'glass_edge': '#487084', 'leaf_light': '#a5dc6c', 'leaf': '#5cb031', 'leaf_deep': '#43911f',
    'sky_top': '#0b2230', 'sky_low': '#1f566e', 'hill': '#2f7a5c', 'hill_low': '#1f5a4a',
    'wave': '#1f7f9c', 'wave_low': '#10506a', 'glow': '#8fd8ea',
}

def preferences_path():
    return app_data_dir() / 'preferences.json'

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
