import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analisis_multimodal import puntuacion_ventana
from transcribir import _rutas_cuda
from shortsai_app import load_output_directory, save_output_directory, score_window, select_clips


def make_words(text, start=0.0, step=0.5):
    words = []
    for index, value in enumerate(text.split()):
        left = start + index * step
        words.append({"word": value, "start": left, "end": left + step * 0.8, "probability": 0.95})
    return words


class MomentSelectionTests(unittest.TestCase):
    def test_cuda_paths_include_ollama_runtime(self):
        with tempfile.TemporaryDirectory() as temporary:
            local_app_data = Path(temporary) / "LocalAppData"
            expected = local_app_data / "Programs" / "Ollama" / "lib" / "ollama" / "cuda_v12"
            expected.mkdir(parents=True)
            paths = _rutas_cuda(
                app_dir=Path(temporary) / "ShortsAI",
                env={"LOCALAPPDATA": str(local_app_data)},
                ollama_executable=""
            )
            self.assertIn(expected, paths)

    def test_selected_output_directory_is_created_and_persisted(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "settings" / "config_salida.json"
            selected = root / "drive" / "ShortsAI"
            saved = save_output_directory(selected, config)
            self.assertTrue(saved.is_dir())
            self.assertEqual(load_output_directory(config), saved)

    def test_invalid_output_config_uses_default(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "config_salida.json"
            config.write_text("{invalid", encoding="utf-8")
            self.assertEqual(load_output_directory(config), __import__("shortsai_app").RESULTS_DIR)

    def test_informative_varied_dialogue_beats_filler(self):
        filler = make_words("eh bueno vale pues esto es lo que hay y nada", step=1.0)
        story = make_words(
            "espera mira el enemigo acaba de aparecer detrás de la puerta no puede ser "
            "hemos perdido todo el equipo pero todavía podemos escapar por el túnel", step=0.5
        )
        filler_score = score_window(filler, 0, 20, "Gameplay")
        story_score = score_window(story, 0, 20, "Gameplay")
        self.assertIsNone(filler_score, "El habla de relleno no debe calificar como momento")
        self.assertIsNotNone(story_score)
        self.assertGreater(story_score["score"], 8)
        self.assertGreater(story_score["content_word_count"], 4)


    def test_audio_visual_activity_alone_cannot_create_clips(self):
        signals = {"visual": [0.8] * 180, "audio": [0.9] * 180}
        with self.assertRaisesRegex(RuntimeError, "no generará clips basándose solo en ruido"):
            select_clips([], 180.0, "Gameplay", "15–30 s", "3", lambda _: None, signals)

    def test_short_utterance_cannot_qualify_a_long_silent_window(self):
        few_words = make_words("mira eso vaya", start=4.0, step=0.1)
        self.assertIsNone(score_window(few_words, 0.0, 24.0, "Gameplay"))

    def test_signal_only_silence_is_not_selected_when_transcript_has_speech(self):
        words = make_words(
            "espera mira el enemigo aparece detrás de la puerta no puede ser "
            "hemos perdido todo el equipo pero todavía podemos escapar por el túnel",
            start=90.0, step=0.6
        )
        transcript = [{"start": words[0]["start"], "end": words[-1]["end"], "words": words}]
        # Señales altas en toda la grabación simulan ruido visual/sonoro también
        # durante los huecos silenciosos: solo se deben elegir ventanas con voz útil.
        signals = {"visual": [1.0] * 180, "audio": [1.0] * 180}
        chosen = select_clips(
            transcript, 180.0, "Gameplay", "15–30 s", "3", lambda _: None, signals
        )
        self.assertTrue(chosen)
        self.assertTrue(all(item["word_count"] >= 8 for item in chosen))
        self.assertTrue(all(item["content_word_count"] >= 4 for item in chosen))

    def test_single_activity_spike_does_not_dominate_window(self):
        isolated = {"visual": [0.0] * 19 + [1.0], "audio": [0.0] * 19 + [1.0]}
        steady = {"visual": [0.3] * 20, "audio": [0.3] * 20}
        isolated_scores = puntuacion_ventana(isolated, 0, 20, "Gameplay")
        steady_scores = puntuacion_ventana(steady, 0, 20, "Gameplay")
        self.assertLess(isolated_scores[0], 0.5)
        self.assertLess(isolated_scores[1], 0.5)
        self.assertGreater(steady_scores[0], 0.25)
        self.assertGreater(steady_scores[1], 0.25)


if __name__ == "__main__":
    unittest.main()

