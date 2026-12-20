"""Regression checks for the desktop studio's portable data and reactive layers."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from sonora import GdkPixbuf
import effects
import services
from lyrics import parse_lyrics
from desktop_settings import validate_settings, ProfileError


class StudioTests(unittest.TestCase):
    def test_layer_preserves_size_and_transparency_on_odd_widths(self):
        for alpha in (True, False):
            image = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, alpha, 8, 151, 87)
            image.fill(0x456789ff)
            foreground = effects.split_foreground(image)
            data = np.frombuffer(foreground.get_pixels(), np.uint8).reshape(87, 151, 4)
            self.assertTrue((data[0, :, 3] == 0).all())
            self.assertTrue((data[-1, :, 3] == 255).all())

    def test_cache_and_folder_priority(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            track = ('Licht', 'Artist')
            lyrics = parse_lyrics('[00:00]ÄÖ\n[00:02]Zwei')
            services.cache_lyrics(root, track, lyrics)
            cached = services.offline(root, track, tmp)
            self.assertEqual(cached.lines, lyrics.lines)
            self.assertEqual(cached.highlight(1000), len('Ä'.encode()))
            (root/'Artist - Licht.lrc').write_text('[00:00]Lokal')
            self.assertEqual(services.offline(root, track, tmp).plain, 'Lokal')

    def test_missing_app_never_falls_back_to_another_source(self):
        with patch('services.streams', return_value=[('player', '13', 'out.monitor')]):
            self.assertEqual(services.resolve('app:unknown'), (None, None))
            self.assertEqual(services.resolve('app:player'), ('out.monitor', '13'))

    def test_shortcut_registration_preserves_existing_bindings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'sonora'
            path = root.parent/'cosmic/com.system76.CosmicSettings.Shortcuts/v1/custom'
            path.parent.mkdir(parents=True)
            existing = '(modifiers: [Super], key: "t"): Spawn("terminal"),'
            path.write_text('{'+existing+'}')
            services.cosmic_shortcuts(root, True)
            services.cosmic_shortcuts(root, True)
            self.assertEqual(path.read_text().count('--toggle-widget'), 2)
            services.cosmic_shortcuts(root, False)
            self.assertIn(existing, path.read_text())
            self.assertNotIn('--toggle-widget', path.read_text())

    def test_profile_validation(self):
        self.assertEqual(validate_settings({'style':'Cymatics'})['style'], 'Cymatics')
        for bad in ({'clock_first':''}, {'edge_style':'unknown'}, {'Stats':'false'}):
            with self.assertRaises(ProfileError):
                validate_settings(bad)

