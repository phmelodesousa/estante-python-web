import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, timedelta
from unittest import mock

import banco
import criar_banco
import regras
from tests.ajuda import cliente_logado
from app import app


class EmprestarTest(unittest.TestCase):
    """Aponta o banco para um arquivo temporário: nunca toca no estante.db."""

    def setUp(self):
        self.fd, self.caminho = tempfile.mkstemp(suffix=".db")
        criar_banco.criar(self.caminho)
        patcher = mock.patch.object(banco, "CAMINHO_PADRAO", self.caminho)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = cliente_logado()
        self.hoje = date.today()

    def tearDown(self):
        os.close(self.fd)
        os.remove(self.caminho)

    # ---------- ajudantes ----------

    def consulta(self, sql, parametros=()):
        with closing(sqlite3.connect(self.caminho)) as con:
            con.row_factory = sqlite3.Row
            return con.execute(sql, parametros).fetchall()

    def id_livro(self, titulo):
        return self.consulta("SELECT id FROM livros WHERE titulo = ?", (titulo,))[0]["id"]

    def id_leitor(self, nome):
        return self.consulta("SELECT id FROM leitores WHERE nome = ?", (nome,))[0]["id"]

    def disponiveis(self, titulo):
        return self.consulta("SELECT disponiveis FROM livros WHERE titulo = ?", (titulo,))[0][0]

    def foto(self):
        """Retrato das tabelas que o empréstimo mexe, para comparar antes e depois."""
        return (
            [tuple(l) for l in self.consulta("SELECT * FROM livros ORDER BY id")],
            [tuple(e) for e in self.consulta("SELECT * FROM emprestimos ORDER BY id")],
        )

    def emprestar(self, titulo, leitor, **extra):
        dados = {"livro_id": self.id_livro(titulo), "leitor_id": self.id_leitor(leitor)}
        dados.update(extra)
        return self.client.post("/emprestimos/novo", data=dados)

    def pegar(self, url):
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        return resposta.get_data(as_text=True)

    # ---------- formulário ----------

    def test_formulario_lista_so_livros_com_exemplar_e_todos_os_leitores(self):
        html = self.pegar("/emprestimos/novo")
        self.assertIn("Dom Casmurro", html)
        self.assertNotIn("Vidas Secas", html)  # 0 de 1: nem aparece
        for nome in ("Ana Souza", "Bruno Lima", "Carla Mendes"):
            self.assertIn(nome, html)

    def test_formulario_mostra_a_data_de_devolucao_em_dd_mm_aaaa(self):
        esperado = (self.hoje + timedelta(days=14)).strftime("%d/%m/%Y")
        self.assertRegex(self.pegar("/emprestimos/novo"), rf'id="data-devolucao">{esperado}<')

    # ---------- sucesso ----------

    def test_emprestar_cria_registro_no_prazo_e_baixa_um_exemplar(self):
        antes = self.disponiveis("Iracema")
        resposta = self.emprestar("Iracema", "Bruno Lima")
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers["Location"].endswith("/emprestimos"))
        self.assertEqual(self.disponiveis("Iracema"), antes - 1)

        html = self.pegar("/emprestimos")
        self.assertIn("flash-sucesso", html)
        self.assertIn("emprestado a Bruno Lima", html)
        linha = html.split("<td>Iracema</td>", 1)[1].split("</tr>")[0]
        self.assertIn("badge-azul", linha)
        self.assertIn("No prazo", linha)

    def test_datas_sao_calculadas_no_servidor(self):
        self.emprestar("Iracema", "Bruno Lima")
        e = self.consulta(
            "SELECT * FROM emprestimos WHERE livro_id = ?", (self.id_livro("Iracema"),)
        )[0]
        self.assertEqual(e["data_emprestimo"], self.hoje.isoformat())
        self.assertEqual(e["data_prevista"], regras.calcular_data_prevista(self.hoje).isoformat())
        self.assertEqual(e["data_prevista"], (self.hoje + timedelta(days=14)).isoformat())
        self.assertIsNone(e["data_devolucao"])

    def test_datas_e_disponibilidade_vindas_do_formulario_sao_ignoradas(self):
        self.emprestar(
            "Iracema", "Bruno Lima",
            data_emprestimo="2000-01-01", data_prevista="2000-01-15",
            data_devolucao="2000-01-02", disponiveis="99", exemplares="99",
        )
        e = self.consulta(
            "SELECT * FROM emprestimos WHERE livro_id = ?", (self.id_livro("Iracema"),)
        )[0]
        self.assertEqual(e["data_emprestimo"], self.hoje.isoformat())
        self.assertEqual(e["data_prevista"], (self.hoje + timedelta(days=14)).isoformat())
        self.assertIsNone(e["data_devolucao"])
        self.assertEqual(self.disponiveis("Iracema"), 1)  # 2 -> 1, não 99

    def test_ultimo_exemplar_some_da_lista_depois_de_emprestado(self):
        self.assertRegex(self.pegar("/emprestimos/novo"), r"<option[^>]*>\s*A Hora da Estrela")  # 1 de 1
        self.emprestar("A Hora da Estrela", "Bruno Lima")
        self.assertEqual(self.disponiveis("A Hora da Estrela"), 0)
        html = self.pegar("/emprestimos/novo")  # o flash cita o título; olhe só as opções
        self.assertNotRegex(html, r"<option[^>]*>\s*A Hora da Estrela")

    # ---------- recusas ----------

    def test_livro_sem_exemplar_e_recusado_sem_alterar_nada(self):
        antes = self.foto()
        resposta = self.emprestar("Vidas Secas", "Ana Souza")  # forçando o POST
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("não tem exemplar disponível", resposta.get_data(as_text=True))
        self.assertEqual(self.foto(), antes)

    def test_leitor_com_3_ativos_e_barrado_sem_alterar_nenhuma_tabela(self):
        # Ana já tem 1 ativo na semente; mais 2 chegam a 3.
        self.emprestar("Iracema", "Ana Souza")
        self.emprestar("Capitães da Areia", "Ana Souza")
        self.assertEqual(
            self.consulta("SELECT COUNT(*) FROM emprestimos WHERE leitor_id = ? AND data_devolucao IS NULL",
                          (self.id_leitor("Ana Souza"),))[0][0], 3)
        antes = self.foto()

        resposta = self.emprestar("Grande Sertão: Veredas", "Ana Souza")
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        self.assertIn("já tem 3 empréstimos ativos", html)
        self.assertIn("flash-erro", html)
        self.assertEqual(self.foto(), antes)

    def test_emprestimo_devolvido_nao_conta_no_limite(self):
        self.emprestar("Iracema", "Ana Souza")
        self.emprestar("Capitães da Areia", "Ana Souza")
        with closing(sqlite3.connect(self.caminho)) as con:
            with con:
                con.execute(
                    "UPDATE emprestimos SET data_devolucao = '2026-01-01' "
                    "WHERE livro_id = ?", (self.id_livro("Iracema"),),
                )
        resposta = self.emprestar("Grande Sertão: Veredas", "Ana Souza")
        self.assertEqual(resposta.status_code, 302)

    def test_ids_invalidos_sao_recusados_sem_alterar_nada(self):
        antes = self.foto()
        casos = [
            {"livro_id": "", "leitor_id": self.id_leitor("Ana Souza")},
            {"livro_id": "abc", "leitor_id": self.id_leitor("Ana Souza")},
            {"livro_id": "999", "leitor_id": self.id_leitor("Ana Souza")},
            {"livro_id": self.id_livro("Iracema"), "leitor_id": ""},
            {"livro_id": self.id_livro("Iracema"), "leitor_id": "999"},
            {},
        ]
        for dados in casos:
            resposta = self.client.post("/emprestimos/novo", data=dados)
            self.assertEqual(resposta.status_code, 200, dados)
            self.assertIn("mensagem-erro", resposta.get_data(as_text=True), dados)
        self.assertEqual(self.foto(), antes)

    def test_erro_mantem_as_escolhas_no_formulario(self):
        self.emprestar("Vidas Secas", "Carla Mendes")
        resposta = self.emprestar("Iracema", "Carla Mendes")
        self.assertEqual(resposta.status_code, 302)
        # leitor escolhido continua selecionado quando o livro é recusado
        resposta = self.client.post(
            "/emprestimos/novo",
            data={"livro_id": self.id_livro("Vidas Secas"), "leitor_id": self.id_leitor("Bruno Lima")},
        )
        html = resposta.get_data(as_text=True)
        self.assertRegex(html, rf'value="{self.id_leitor("Bruno Lima")}"\s*selected')

    # ---------- banco: um único commit ----------

    def test_falha_no_meio_desfaz_o_decremento(self):
        antes = self.foto()
        with self.assertRaises(sqlite3.IntegrityError):  # leitor 999 não existe: o INSERT falha
            banco.registrar_emprestimo(
                self.id_livro("Iracema"), 999, self.hoje, self.hoje + timedelta(days=14), 3
            )
        self.assertEqual(self.foto(), antes)  # o UPDATE de disponiveis também foi desfeito

    def test_funcao_do_banco_recusa_com_excecoes_proprias(self):
        antes = self.foto()
        with self.assertRaises(banco.LivroSemExemplar):
            banco.registrar_emprestimo(
                self.id_livro("Vidas Secas"), self.id_leitor("Ana Souza"),
                self.hoje, self.hoje + timedelta(days=14), 3,
            )
        with self.assertRaises(banco.LeitorNoLimite):
            banco.registrar_emprestimo(
                self.id_livro("Iracema"), self.id_leitor("Ana Souza"),
                self.hoje, self.hoje + timedelta(days=14), 1,  # limite 1: Ana já tem 1
            )
        self.assertEqual(self.foto(), antes)

    def test_menu_e_botao_na_lista(self):
        self.assertRegex(self.pegar("/emprestimos/novo"), r'menu-item ativo"\s*href="/emprestimos"')
        self.assertIn('href="/emprestimos/novo"', self.pegar("/emprestimos"))


if __name__ == "__main__":
    unittest.main()
