import tempfile
import unittest
from pathlib import Path
from jarvis_bot.analise_estatistica import calcular_estatisticas, gerar_analise_estatistica

class TestAnaliseDescritiva(unittest.TestCase):
    def test_calculos(self):
        r, v = calcular_estatisticas([{'v': x} for x in [1,2,3,4,20,None,True]], 'v')
        self.assertEqual(r['quantidade'], 5)
        self.assertEqual(r['media'], 6)
        self.assertEqual(r['outliers'], 1)
        self.assertEqual(r['descartados'], 2)
        self.assertIn(20, v)

    def test_sem_dados(self):
        with self.assertRaises(ValueError):
            calcular_estatisticas([{'v': None}], 'v')

    def test_painel_sandbox(self):
        with tempfile.TemporaryDirectory() as pasta:
            for valores in [[-2, 0, 1, 2, 30], [5], [3]*35, list(range(35))]:
                _, caminho = gerar_analise_estatistica([{'v': x} for x in valores], 'v', pasta_saida=pasta)
                self.assertEqual(Path(caminho).read_bytes()[:8], b'\x89PNG\r\n\x1a\n')
