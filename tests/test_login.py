import os
import re
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest import mock

import banco
import criar_banco
from app import app


class LoginTest(unittest.TestCase):
    """Aponta o banco para um arquivo temporário: nunca toca no estante.db."""

    def setUp(self):
        self.fd, self.caminho = tempfile.mkstemp(suffix=".db")
        criar_banco.criar(self.caminho)
        patcher = mock.patch.object(banco, "CAMINHO_PADRAO", self.caminho)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = app.test_client()  # de propósito: sem login

    def tearDown(self):
        os.close(self.fd)
        os.remove(self.caminho)

    def entrar(self, usuario="admin", senha="trocar123"):
        return self.client.post("/login", data={"usuario": usuario, "senha": senha})

    def sessao(self):
        with self.client.session_transaction() as sessao:
            return dict(sessao)

    def foto(self):
        with closing(sqlite3.connect(self.caminho)) as con:
            return [tuple(l) for t in ("livros", "leitores", "emprestimos")
                    for l in con.execute(f"SELECT * FROM {t} ORDER BY id")]

    # ---------- sem login, tudo bloqueia ----------

    def test_toda_rota_menos_login_e_static_manda_para_o_login(self):
        verificadas = 0
        for regra in app.url_map.iter_rules():
            if regra.endpoint in ("static", "login"):
                continue
            url = regra.rule
            for argumento in regra.arguments:
                url = url.replace(f"<int:{argumento}>", "1")
            for metodo in sorted(regra.methods & {"GET", "POST"}):
                resposta = self.client.open(url, method=metodo)
                self.assertEqual(resposta.status_code, 302, f"{metodo} {url}")
                self.assertTrue(resposta.headers["Location"].endswith("/login"), f"{metodo} {url}")
                verificadas += 1
        self.assertGreaterEqual(verificadas, 20)  # garante que o laço percorreu as rotas de verdade

    def test_telas_principais_pelo_navegador(self):
        for url in ("/", "/livros", "/leitores", "/emprestimos", "/emprestimos/novo", "/livros/novo"):
            resposta = self.client.get(url)
            self.assertEqual(resposta.status_code, 302, url)
            self.assertTrue(resposta.headers["Location"].endswith("/login"), url)

    def test_aviso_de_login_aparece_na_tela_de_login(self):
        html = self.client.get("/", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Faça login para continuar.", html)

    def test_post_sem_login_nao_altera_nada(self):
        antes = self.foto()
        self.client.post("/emprestimos/1/devolver")
        self.client.post("/livros/8/excluir")
        self.client.post("/leitores/novo", data={"nome": "X", "email": "x@x.com"})
        self.client.post("/emprestimos/novo", data={"livro_id": 8, "leitor_id": 1})
        self.assertEqual(self.foto(), antes)

    def test_static_continua_livre(self):
        resposta = self.client.get("/static/style.css")
        self.assertEqual(resposta.status_code, 200)
        resposta.close()

    # ---------- a tela de login ----------

    def test_tela_de_login_e_centralizada_e_sem_menu(self):
        resposta = self.client.get("/login")
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        self.assertIn("layout-login", html)
        self.assertIn("login-caixa", html)
        self.assertIn('type="password"', html)
        self.assertNotIn("menu-item", html)
        self.assertNotIn("Olá,", html)

    def test_pagina_inexistente_sem_login_nao_mostra_o_menu(self):
        resposta = self.client.get("/nao-existe")
        self.assertEqual(resposta.status_code, 404)
        self.assertNotIn("menu-item", resposta.get_data(as_text=True))

    # ---------- entrar ----------

    def test_admin_com_a_senha_certa_entra(self):
        resposta = self.entrar()
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers["Location"].endswith("/"))
        self.assertEqual(self.sessao().get("usuario"), "admin")
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Olá, admin", html)
        self.assertIn("Login realizado!", html)
        self.assertRegex(html, r'action="/logout">\s*<button[^>]*>Sair</button>')

    def test_telas_abrem_depois_do_login(self):
        self.entrar()
        for url in ("/", "/livros", "/leitores", "/emprestimos"):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_senha_errada_nao_entra(self):
        resposta = self.entrar(senha="errada")
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Usuário ou senha inválidos.", resposta.get_data(as_text=True))
        self.assertNotIn("usuario", self.sessao())
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_usuario_inexistente_recebe_a_mesma_mensagem(self):
        errada = self.entrar(senha="errada").get_data(as_text=True)
        inexistente = self.entrar(usuario="fantasma", senha="trocar123").get_data(as_text=True)
        mensagem = "Usuário ou senha inválidos."
        self.assertIn(mensagem, errada)
        self.assertIn(mensagem, inexistente)
        self.assertNotIn("usuario", self.sessao())

    def test_campos_vazios_pedem_usuario_e_senha(self):
        for dados in ({"usuario": "", "senha": ""}, {"usuario": "admin", "senha": ""}, {}):
            resposta = self.client.post("/login", data=dados)
            self.assertEqual(resposta.status_code, 200)
            self.assertIn("Informe usuário e senha.", resposta.get_data(as_text=True))
        self.assertNotIn("usuario", self.sessao())

    def test_usuario_digitado_volta_no_campo_mas_a_senha_nunca(self):
        html = self.entrar(usuario="admin", senha="errada").get_data(as_text=True)
        self.assertIn('value="admin"', html)
        self.assertNotIn("errada", html)

    def test_injecao_de_sql_no_usuario_nao_entra(self):
        resposta = self.entrar(usuario="' OR 1=1 --", senha="x")
        self.assertEqual(resposta.status_code, 200)
        self.assertNotIn("usuario", self.sessao())

    def test_quem_ja_esta_logado_e_levado_ao_painel(self):
        self.entrar()
        resposta = self.client.get("/login")
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers["Location"].endswith("/"))

    # ---------- sair ----------

    def test_sair_encerra_a_sessao_e_as_telas_voltam_a_bloquear(self):
        self.entrar()
        self.assertEqual(self.client.get("/livros").status_code, 200)

        resposta = self.client.post("/logout")
        self.assertEqual(resposta.status_code, 302)
        self.assertTrue(resposta.headers["Location"].endswith("/login"))
        self.assertNotIn("usuario", self.sessao())
        self.assertIn("Você saiu.", self.client.get("/login").get_data(as_text=True))

        for url in ("/", "/livros", "/emprestimos"):
            resposta = self.client.get(url)
            self.assertEqual(resposta.status_code, 302, url)
            self.assertTrue(resposta.headers["Location"].endswith("/login"), url)

    def test_sair_nao_funciona_por_link_get(self):
        self.entrar()
        self.assertEqual(self.client.get("/logout").status_code, 405)
        self.assertEqual(self.sessao().get("usuario"), "admin")

    # ---------- regras do projeto ----------

    def test_senha_do_admin_nao_esta_em_texto_puro(self):
        with closing(sqlite3.connect(self.caminho)) as con:
            hash_ = con.execute("SELECT senha_hash FROM usuarios WHERE nome = 'admin'").fetchone()[0]
        self.assertNotIn("trocar123", hash_)

    def test_todo_route_fica_acima_do_login_required(self):
        with open("app.py", encoding="utf-8") as arquivo:
            fonte = arquivo.read()
        for bloco in re.findall(r"((?:@\w[^\n]*\n)+)def ", fonte):
            linhas = [l for l in bloco.strip().split("\n") if l.startswith("@")]
            if "@login_required" in linhas:
                self.assertTrue(linhas[0].startswith("@app.route"), bloco)
                self.assertLess(
                    next(i for i, l in enumerate(linhas) if l.startswith("@app.route")),
                    linhas.index("@login_required"),
                )


if __name__ == "__main__":
    unittest.main()
