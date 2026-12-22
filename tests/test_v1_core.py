"""Быстрые офлайн-проверки ядра AutoCut AI v1.0.

Запуск: python tests/test_v1_core.py
"""

import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

import numpy as np

import edl
import laughter
import music
import multireel_core as core
import studio_engine as studio
from json_tools import extract_json
from scene_polish import (
    has_laughter,
    polish_groups,
)


class JsonTests(unittest.TestCase):
    def test_json_from_wrappers(self):
        self.assertEqual(
            extract_json('```json\n{"a": 1}\n```'),
            {"a": 1},
        )
        self.assertEqual(
            extract_json('Вот ответ:\n{"groups": []}\nГотово'),
            {"groups": []},
        )
        self.assertEqual(
            extract_json('["001", "002"]'),
            ["001", "002"],
        )
        with self.assertRaises(ValueError):
            extract_json("тут нет json")


class DecoderTests(unittest.TestCase):
    def test_single_decoder_tolerates_formats(self):
        raw = (
            'Вот план:\n{"groups":[{"title":"Сцена 1","score":"8/10",'
            '"reason":"реакция","clips":[{"start":"00:00:04.2",'
            '"end":7.8,"effect":"приближение","replay":"false"}]}]}\nГотово.'
        )
        groups = studio.decode_groups(raw, 20)
        self.assertEqual(groups[0]["score"], 8)
        self.assertEqual(groups[0]["clips"][0]["effect"], "zoom")
        plan, total, found, selected = studio.process_result(
            raw, 20, 15, False
        )
        self.assertLessEqual(total, 15)
        self.assertGreater(found, 0)
        self.assertGreater(selected, 0)
        self.assertIn("Причина: реакция", plan)

    def test_multi_roundtrip(self):
        sources = core.make_sources(["/tmp/a.mp4", "/tmp/b.mp4"], [30, 40])
        raw = (
            '```json\n{"groups":[{"title":"Шутка","score":"9/10",'
            '"reason":"контраст","clips":[{"source":"VIDEO_02",'
            '"start":1.5,"end":4.2,"effect":"bw","replay":false}]}]}\n```'
        )
        groups = core.decode_groups(raw, sources)
        self.assertEqual(groups[0]["clips"][0]["source"], "VIDEO_02")
        plan, total = core.build_plan(groups, 20, sources, True)
        parsed = core.parse_plan(plan)
        self.assertEqual(parsed[0]["source"], "VIDEO_02")
        self.assertLessEqual(total, 20)


class ScenePolishTests(unittest.TestCase):
    def setUp(self):
        self.entries = {
            "VIDEO_01": {
                "duration": 30.0,
                "events_data": {
                    "events": [
                        {
                            "type": "laughter",
                            "time": 8.5,
                            "duration": 1.2,
                            "score": 0.7,
                        },
                        {
                            "type": "laughter",
                            "time": 12.5,
                            "duration": 0.8,
                            "score": 0.75,
                        },
                    ]
                },
            }
        }

    def test_laughter_must_be_reaction_near_end(self):
        good = {
            "clips": [
                {
                    "source": "VIDEO_01",
                    "start": 4.0,
                    "end": 12.0,
                    "title": "Шутка",
                }
            ]
        }
        self.assertTrue(has_laughter(good, self.entries))

        early_entries = {
            "VIDEO_01": {
                "duration": 30.0,
                "events_data": {
                    "events": [
                        {
                            "type": "laughter",
                            "time": 2.0,
                            "duration": 1.0,
                            "score": 0.7,
                        }
                    ]
                },
            }
        }
        early = {
            "clips": [
                {
                    "source": "VIDEO_01",
                    "start": 4.0,
                    "end": 12.0,
                    "title": "Шутка",
                }
            ]
        }
        self.assertFalse(has_laughter(early, early_entries))

        silent = {
            "clips": [
                {
                    "source": "VIDEO_01",
                    "start": 20.0,
                    "end": 26.0,
                    "title": "Тишина",
                }
            ]
        }
        self.assertFalse(has_laughter(silent, self.entries))

    def test_context_merge_and_strict_gate(self):
        groups = [
            {
                "title": "Один",
                "score": 8,
                "reason": "раз",
                "clips": [
                    {
                        "source": "VIDEO_01",
                        "start": 3.0,
                        "end": 9.0,
                        "effect": "none",
                        "replay": False,
                    }
                ],
            },
            {
                "title": "Два",
                "score": 9,
                "reason": "два",
                "clips": [
                    {
                        "source": "VIDEO_01",
                        "start": 10.0,
                        "end": 12.0,
                        "effect": "none",
                        "replay": False,
                    }
                ],
            },
            {
                "title": "Тишина",
                "score": 10,
                "reason": "нет",
                "clips": [
                    {
                        "source": "VIDEO_01",
                        "start": 22.0,
                        "end": 25.0,
                        "effect": "none",
                        "replay": False,
                    }
                ],
            },
        ]
        fitted, stats = polish_groups(
            groups,
            self.entries,
            strict_laughter=True,
            limit=60,
        )
        self.assertEqual(stats["gated_out"], 1)
        self.assertEqual(len(fitted), 1)
        clip = fitted[0]["clips"][0]
        self.assertLessEqual(clip["start"], 3.0)
        self.assertGreaterEqual(clip["end"], 10.0)
        self.assertLessEqual(fitted[0]["duration"], 60.0)


class EdlTests(unittest.TestCase):
    def test_cmx3600_and_mixed_fps(self):
        clips = [
            {
                "source": "VIDEO_01",
                "start": 1.0,
                "end": 3.0,
                "title": "Сцена один",
            },
            {
                "source": "VIDEO_02",
                "start": 8.0,
                "end": 12.0,
                "title": "Сцена два",
            },
        ]
        text = edl.build_edl(
            clips,
            sources={
                "VIDEO_01": "C:/video/a.mp4",
                "VIDEO_02": "C:/video/b.mp4",
            },
            source_fps={"VIDEO_01": 25, "VIDEO_02": 30},
            title="AutoCut AI test",
        )
        self.assertIn("TITLE: AutoCut AI test", text)
        self.assertIn("FCM: NON-DROP FRAME", text)
        self.assertIn("001  VIDEO_01 V", text)
        self.assertIn("002  VIDEO_02 V", text)
        self.assertIn("00:00:01:00 00:00:03:00", text)
        self.assertIn("00:00:08:00 00:00:12:00", text)
        self.assertIn("00:00:02:00 00:00:06:00", text)

    def test_write_and_probe_skip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.edl"
            edl.write_edl(
                str(path),
                [
                    {
                        "source": "VIDEO_01",
                        "start": 0.0,
                        "end": 2.0,
                        "title": "Тест",
                    }
                ],
                sources={"VIDEO_01": "C:/video/a.mp4"},
                source_fps={"VIDEO_01": 25},
                title="AutoCut AI test",
            )
            self.assertTrue(path.is_file())
            self.assertIn(
                "FCM: NON-DROP FRAME",
                path.read_text(encoding="utf-8"),
            )


class MediaHelpersTests(unittest.TestCase):
    def test_music_writes_stereo_wav(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "music.wav"
            music.synthesize(str(path), 2.0)
            with wave.open(str(path), "rb") as file:
                self.assertEqual(file.getnchannels(), 2)
                self.assertEqual(file.getframerate(), 48000)
                self.assertEqual(file.getnframes(), 96000)

    def test_laughter_model_runs(self):
        if not laughter.available():
            self.skipTest("YAMNet/onnxruntime недоступны")
        silence = np.zeros(24000, dtype=np.float32)
        result = laughter.detect_laughter(silence, sensitivity=0)
        self.assertIsInstance(result, list)


if __name__ == "__main__":
    unittest.main(verbosity=2)
