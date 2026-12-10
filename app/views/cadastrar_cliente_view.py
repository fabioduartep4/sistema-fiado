"""Cadastro de cliente novo (PySide6).

Aberto pelo botão "+ Novo Cliente" da tela "Clientes" (ou Ctrl+N), através
de :class:`CadastrarClienteDialog`. Usa o mesmo formulário da edição
(``app.views.formulario_cliente``). Depois de salvar, a janela fecha e
quem a abriu mostra a ficha do cliente novo (ver ``ClientesView``).
"""

from __future__ import annotations

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from app.config.logging_config import logger
from app.controllers.cliente_controller import ClienteController
from app.services.auth_service import UsuarioAutenticado
from app.utils.exceptions import ErroDeNegocio
from app.utils.icons import icone
from app.views.componentes import preparar_para_teclado
from app.views.formulario_cliente import FormularioClienteWidget


class CadastrarClienteDialog(QDialog):
    """Cadastro de um cliente novo.

    Depois de ``exec()`` aceito, ``cliente_id`` é o id do cliente criado.
    """

    def __init__(self, usuario_logado: UsuarioAutenticado, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = ClienteController(usuario_logado)
        self.cliente_id: str | None = None

        self.setWindowTitle("Novo Cliente")
        self.setMinimumWidth(520)

        titulo = QLabel("Novo Cliente")
        titulo.setStyleSheet("font-size: 20px; font-weight: 700;")

        self._formulario = FormularioClienteWidget()

        botao_cancelar = QPushButton("Cancelar")
        botao_cancelar.setIcon(icone("X"))
        botao_cancelar.setMinimumHeight(42)
        botao_cancelar.setAutoDefault(False)
        botao_cancelar.clicked.connect(self.reject)

        botao_salvar = QPushButton("Salvar Cliente")
        botao_salvar.setIcon(icone("DEVICE_FLOPPY", cor="#ffffff"))
        botao_salvar.setMinimumHeight(42)
        botao_salvar.setProperty("importancia", "primaria")
        botao_salvar.setAutoDefault(False)
        botao_salvar.clicked.connect(self._salvar)

        layout_botoes = QHBoxLayout()
        layout_botoes.addWidget(botao_cancelar, 1)
        layout_botoes.addWidget(botao_salvar, 2)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(titulo)
        layout.addWidget(self._formulario)
        layout.addStretch()
        layout.addSpacing(8)
        layout.addLayout(layout_botoes)
        preparar_para_teclado(self)
        self._formulario.campo_nome_principal.setFocus()

    def _salvar(self) -> None:
        try:
            nome, apelidos, telefones, compradores, limite = self._formulario.dados()
        except ValueError as exc:
            QMessageBox.warning(self, "Confira os dados", str(exc))
            return

        try:
            cliente = self._controller.cadastrar(
                nome_principal=nome,
                nomes_alternativos=apelidos,
                telefones=telefones,
                compradores=compradores,
                limite_fiado=limite,
            )
        except (ErroDeNegocio, ValueError) as exc:
            QMessageBox.warning(self, "Não foi possível cadastrar o cliente", str(exc))
            return
        except Exception:
            logger.exception("Falha inesperada ao cadastrar cliente.")
            QMessageBox.critical(
                self,
                "Erro inesperado",
                "Não foi possível cadastrar o cliente. Verifique a conexão com o banco de dados.",
            )
            return

        self.cliente_id = cliente.id
        self.accept()
