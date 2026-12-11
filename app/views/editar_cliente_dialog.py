"""Diálogo de edição de cliente (PySide6).

Aberto a partir da Ficha do Cliente (botão "Editar Cliente"). Usa o mesmo
formulário do cadastro (``app.views.formulario_cliente``), já preenchido
com os dados atuais do cliente.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget

from app.services.cliente_service import ClienteFicha
from app.utils.icons import icone
from app.views.componentes import preparar_para_teclado
from app.views.formulario_cliente import FormularioClienteWidget


class EditarClienteDialog(QDialog):
    """Edição de nome principal, apelidos, telefones, compradores e limite
    de fiado de um cliente existente."""

    def __init__(self, ficha: ClienteFicha, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Editar Cliente — {ficha.nome_principal}")
        self.setMinimumWidth(520)

        titulo = QLabel(f"Editar Cliente — {ficha.nome_principal} (cód. {ficha.id_visivel})")
        titulo.setStyleSheet("font-size: 20px; font-weight: 700;")
        titulo.setWordWrap(True)

        self._formulario = FormularioClienteWidget(ficha)

        botao_cancelar = QPushButton("Cancelar")
        botao_cancelar.setIcon(icone("X"))
        botao_cancelar.setMinimumHeight(42)
        botao_cancelar.setAutoDefault(False)
        botao_cancelar.clicked.connect(self.reject)

        botao_salvar = QPushButton("Salvar Alterações")
        botao_salvar.setIcon(icone("DEVICE_FLOPPY", cor="#ffffff"))
        botao_salvar.setMinimumHeight(42)
        botao_salvar.setProperty("importancia", "primaria")
        botao_salvar.setAutoDefault(False)
        botao_salvar.clicked.connect(self._validar_e_aceitar)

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

    def _validar_e_aceitar(self) -> None:
        try:
            self._dados = self._formulario.dados()
        except ValueError as exc:
            QMessageBox.warning(self, "Confira os dados", str(exc))
            return
        self.accept()

    def dados(self) -> tuple[str, list[str], list[str], list[str], Optional[Decimal]]:
        """Retorna (nome_principal, nomes_alternativos, telefones, compradores, limite_fiado)."""
        return self._dados
