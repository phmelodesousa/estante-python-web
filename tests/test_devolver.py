import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date
from unittest import mock

import banco
import criar_banco
from tests.ajuda import cliente_logado
from app import app


class DevolverTest(unittest.TestCase):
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

    def emprestimo_de(self, titulo):
        return self.consulta(
            "SELECT e.* FROM emprestimos e JOIN livros l ON l.id = e.livro_id WHERE l.titulo = ?",
            (titulo,),
        )[0]

    def disponiveis(self, titulo):
        return self.consulta("SELECT disponiveis FROM livros WHERE titulo = ?", (titulo,))[0][0]

    def foto(self):
        return (
            [tuple(l) for l in self.consulta("SELECT * FROM livros ORDER BY id")],
            [tuple(e) for e in self.consulta("SELECT * FROM emprestimos ORDER BY id")],
        )

    def devolver(self, titulo, **dados):
        emprestimo = self.emprestimo_de(titulo)
        return self.client.post(f"/emprestimos/{emprestimo['id']}/devolver", data=dados)

    def pegar(self, url):
        resposta = self.client.get(url)
        self.assertEqual(resposta.status_code, 200)
        return resposta.get_data(as_text=True)

    # ---------- botão na lista ----------

    def test_so_os_nao_devolvidos_tem_botao_devolver(self):
        html = self.pegar("/emprestimos")
        self.assertEqual(html.count(">Devolver</button>"), 3)
        self.devolver("Vidas Secas")
        html = self.pegar("/emprestimos")
        self.assertEqual(html.count(">Devolver</button>"), 2)

    def test_botao_e_um_formulario_post_nunca_um_link(self):
        html = self.pegar("/emprestimos")
        self.assertIn('method="post"', html)
        self.assertNotRegex(html, r'<a [^>]*href="[^"]*/devolver"')

    # ---------- devolver ----------

    def test_devolver_muda_status_e_devolve_o_exemplar(self):
        antes = self.disponiveis("Vidas Secas")  # 0 de 1
        resposta = self.devolver("Vidas Secas")
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers["Location"].endswith("/emprestimos"))
        self.assertEqual(self.disponiveis("Vidas Secas"), antes + 1)
        self.assertEqual(self.emprestimo_de("Vidas Secas")["data_devolucao"], self.hoje.isoformat())

        html = self.pegar("/emprestimos")
        self.assertIn("flash-sucesso", html)
        self.assertIn("devolvido por Bruno Lima", html)
        linha = html.split("<td>Vidas Secas</td>", 1)[1].split("</tr>")[0]
        self.assertRegex(linha, r"badge-cinza\">Devolvido<")

    def test_livro_devolvido_volta_a_aparecer_para_emprestar(self):
        self.assertNotRegex(self.pegar("/emprestimos/novo"), r"<option[^>]*>\s*Vidas Secas")
        self.devolver("Vidas Secas")
        self.assertRegex(self.pegar("/emprestimos/novo"), r"<option[^>]*>\s*Vidas Secas")

    # ---------- devolver de novo ----------

    def test_devolver_de_novo_e_recusado_e_nao_soma_exemplar(self):
        self.devolver("Vidas Secas")
        depois_da_primeira = self.foto()

        resposta = self.devolver("Vidas Secas")  # como voltar no navegador e clicar de novo
        self.assertEqual(resposta.status_code, 302)
        html = self.pegar("/emprestimos")
        self.assertIn("flash-erro", html)
        self.assertIn("já foi devolvido", html)
        self.assertEqual(self.foto(), depois_da_primeira)
        self.assertEqual(self.disponiveis("Vidas Secas"), 1)

    def test_a_funcao_do_banco_tambem_recusa_a_segunda_devolucao(self):
        e = self.emprestimo_de("Vidas Secas")
        banco.registrar_devolucao(e["id"], self.hoje)
        antes = self.foto()
        with self.assertRaises(banco.EmprestimoJaDevolvido):
            banco.registrar_devolucao(e["id"], self.hoje)
        self.assertEqual(self.foto(), antes)

    # ---------- filtros ----------

    def test_atrasado_da_semente_devolvido_sai_do_filtro_atrasados(self):
        self.assertIn("O Cortiço", self.pegar("/emprestimos?status=atrasados"))
        self.devolver("O Cortiço")
        html = self.pegar("/emprestimos?status=atrasados")
        self.assertIn("Nenhum empréstimo atrasado", html)
        self.assertNotIn("<td>O Cortiço</td>", html)
        self.assertIn("<td>O Cortiço</td>", self.pegar("/emprestimos?status=devolvidos"))

    def test_depois_de_devolver_volta_para_o_mesmo_filtro(self):
        resposta = self.devolver("O Cortiço", status="atrasados")
        self.assertTrue(resposta.headers["Location"].endswith("/emprestimos?status=atrasados"))
        resposta = self.devolver("Dom Casmurro", status="banana")
        self.assertTrue(resposta.headers["Location"].endswith("/emprestimos"))

    # ---------- só POST, 404 e atomicidade ----------

    def test_get_nao_devolve_nada(self):
        e = self.emprestimo_de("Vidas Secas")
        antes = self.foto()
        resposta = self.client.get(f"/emprestimos/{e['id']}/devolver")
        self.assertEqual(resposta.status_code, 405)
        self.assertEqual(self.foto(), antes)

    def test_emprestimo_inexistente_da_404(self):
        antes = self.foto()
        self.assertEqual(self.client.post("/emprestimos/999/devolver").status_code, 404)
        self.assertEqual(self.foto(), antes)

    def test_falha_ao_somar_o_exemplar_desfaz_a_data_de_devolucao(self):
        # estado inconsistente de propósito: disponiveis já igual a exemplares
        with closing(sqlite3.connect(self.caminho)) as con:
            with con:
                con.execute("UPDATE livros SET disponiveis = exemplares WHERE titulo = 'Vidas Secas'")
        antes = self.foto()
        e = self.emprestimo_de("Vidas Secas")
        with self.assertRaises(sqlite3.IntegrityError):  # CHECK disponiveis <= exemplares
            banco.registrar_devolucao(e["id"], self.hoje)
        self.assertEqual(self.foto(), antes)  # nem a data de devolução ficou gravada


if __name__ == "__main__":
    unittest.main()
