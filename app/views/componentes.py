"""Componentes de interface reutilizáveis entre telas.

Contém ``ListaDinamicaWidget``, usado nos campos multivalorados e opcionais
do cadastro de cliente (nomes alternativos, telefones e compradores), e
``CampoBuscaClienteWidget``, usado em toda tela que precisa escolher um
cliente por nome só pelo nome, sem tabela (Adicionar Compra, Receber
Conta — a tela "Clientes" tem sua própria busca com tabela de status,
ver ``app.views.clientes_view``).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDateEdit,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.config.tema import cores_do_tema_aplicado
from app.controllers.cliente_controller import ClienteController
from app.services.cliente_service import ClienteBusca
from app.utils.icons import icone
from app.views.busca_cliente_worker import BuscaClienteWorker

_INTERVALO_DEBOUNCE_MS = 300

# Adicionar Compra e Receber Conta abrem sempre do mesmo tamanho.
TAMANHO_DIALOGO_LANCAMENTO = (520, 720)
# Até onde dá para encolher a janela sem cortar nada.
TAMANHO_MINIMO_DIALOGO_LANCAMENTO = (440, 720)


class _FluxoLayout(QLayout):
    """Layout que põe os widgets lado a lado e quebra a linha quando acaba
    o espaço (como palavras num texto). Usado nas etiquetas de
    :class:`ListaDinamicaWidget`."""

    def __init__(self, parent: QWidget | None = None, espaco: int = 6) -> None:
        super().__init__(parent)
        self._itens: list = []
        self._espaco = espaco
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802 (nome exigido pelo Qt)
        self._itens.append(item)

    def count(self) -> int:
        return len(self._itens)

    def itemAt(self, indice: int):  # noqa: N802
        return self._itens[indice] if 0 <= indice < len(self._itens) else None

    def takeAt(self, indice: int):  # noqa: N802
        return self._itens.pop(indice) if 0 <= indice < len(self._itens) else None

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, largura: int) -> int:  # noqa: N802
        return self._arrumar(QRect(0, 0, largura, 0), so_medir=True)

    def setGeometry(self, retangulo: QRect) -> None:  # noqa: N802
        super().setGeometry(retangulo)
        self._arrumar(retangulo, so_medir=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        tamanho = QSize()
        for item in self._itens:
            tamanho = tamanho.expandedTo(item.minimumSize())
        return tamanho

    def _arrumar(self, retangulo: QRect, so_medir: bool) -> int:
        x, y, altura_linha = retangulo.x(), retangulo.y(), 0
        for item in self._itens:
            tamanho = item.sizeHint()
            if x + tamanho.width() > retangulo.right() and altura_linha > 0:
                x, y, altura_linha = retangulo.x(), y + altura_linha + self._espaco, 0
            if not so_medir:
                item.setGeometry(QRect(QPoint(x, y), tamanho))
            x += tamanho.width() + self._espaco
            altura_linha = max(altura_linha, tamanho.height())
        return y + altura_linha - retangulo.y()


class _Etiqueta(QFrame):
    """Um item de :class:`ListaDinamicaWidget`: o texto e um "×" para remover."""

    remover = Signal(object)

    def __init__(self, texto: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.texto = texto
        cores = cores_do_tema_aplicado()
        self.setStyleSheet(
            f"QFrame {{ background: {cores['fundo_hover']}; border: 1px solid {cores['destaque']};"
            " border-radius: 12px; }"
            f"QLabel {{ color: {cores['destaque']}; background: transparent; border: none; }}"
            f"QToolButton {{ color: {cores['destaque']}; background: transparent; border: none;"
            " font-weight: 700; padding: 0 4px; }"
        )
        # Altura fixa: com menos que o dobro do arredondamento, o Qt desenha
        # os cantos retos.
        self.setFixedHeight(28)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 2, 4, 2)
        layout.setSpacing(2)
        layout.addWidget(QLabel(texto))
        botao_remover = QToolButton()
        botao_remover.setText("×")
        botao_remover.setToolTip(f"Remover {texto}")
        botao_remover.setCursor(Qt.CursorShape.PointingHandCursor)
        botao_remover.clicked.connect(lambda: self.remover.emit(self))
        layout.addWidget(botao_remover)


class ListaDinamicaWidget(QWidget):
    """Campo de formulário para uma lista de textos (telefones, apelidos...).

    Digita no campo e Enter (ou "Adicionar") vira uma etiqueta embaixo; o
    "×" de cada etiqueta remove. Sem itens, não ocupa espaço com uma lista
    vazia.
    """

    def __init__(self, rotulo: str, placeholder: str, dica: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)

        titulo = QLabel(f"<b>{rotulo}</b>" + (f"  {dica}" if dica else ""))
        titulo.setWordWrap(True)

        self._campo_novo_item = QLineEdit()
        self._campo_novo_item.setPlaceholderText(placeholder)
        self._campo_novo_item.setMinimumHeight(36)
        self._campo_novo_item.returnPressed.connect(self._adicionar_item)

        botao_adicionar = QPushButton("Adicionar")
        botao_adicionar.setIcon(icone("PLUS"))
        botao_adicionar.setMinimumHeight(36)
        botao_adicionar.clicked.connect(self._adicionar_item)

        self._area_etiquetas = QWidget()
        self._fluxo = _FluxoLayout(self._area_etiquetas)
        self._area_etiquetas.hide()

        layout_entrada = QHBoxLayout()
        layout_entrada.addWidget(self._campo_novo_item, 1)
        layout_entrada.addWidget(botao_adicionar)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(titulo)
        layout.addLayout(layout_entrada)
        layout.addWidget(self._area_etiquetas)

    def _etiquetas(self) -> list[_Etiqueta]:
        return [self._fluxo.itemAt(i).widget() for i in range(self._fluxo.count())]

    def _incluir(self, texto: str) -> None:
        etiqueta = _Etiqueta(texto)
        etiqueta.remover.connect(self._remover)
        self._fluxo.addWidget(etiqueta)
        self._area_etiquetas.show()

    def _remover(self, etiqueta: _Etiqueta) -> None:
        self._fluxo.removeWidget(etiqueta)
        etiqueta.hide()
        etiqueta.deleteLater()
        self._area_etiquetas.setVisible(self._fluxo.count() > 0)

    def _adicionar_item(self) -> None:
        texto = self._campo_novo_item.text().strip()
        if texto:
            self._incluir(texto)
            self._campo_novo_item.clear()
        self._campo_novo_item.setFocus()

    def itens(self) -> list[str]:
        """Os itens da lista — mais o que ficou digitado no campo sem clicar em
        "Adicionar" (senão ele se perderia ao salvar)."""
        itens = [etiqueta.texto for etiqueta in self._etiquetas()]
        pendente = self._campo_novo_item.text().strip()
        if pendente:
            itens.append(pendente)
        return itens

    def limpar(self) -> None:
        """Remove todos os itens e limpa o campo."""
        for etiqueta in self._etiquetas():
            self._remover(etiqueta)
        self._campo_novo_item.clear()

    def definir_itens(self, itens: list[str]) -> None:
        """Substitui os itens da lista pelos informados."""
        self.limpar()
        for texto in itens:
            self._incluir(texto)


class CampoBuscaClienteWidget(QWidget):
    """Campo de busca de cliente por nome, com debounce, thread própria e resultados.

    Reúne o padrão usado em Adicionar Compra e Receber Conta (quando
    abertas sem cliente pré-selecionado): campo de texto com *debounce* de
    ``_INTERVALO_DEBOUNCE_MS``, busca executada em uma
    :class:`~app.views.busca_cliente_worker.BuscaClienteWorker` (fora da
    thread da UI), contador de sequência para descartar resultados
    desatualizados, e lista de resultados clicável.

    Emite:
        resultado_clicado: ``(cliente_id, nome_principal)`` quando um
            resultado é clicado uma vez — usado por telas que selecionam o
            cliente e seguem para um formulário (Adicionar Compra, Receber
            Conta).
        resultado_ativado: ``(cliente_id, nome_principal)`` quando um
            resultado é clicado duas vezes — usado pela tela de Buscar
            Cliente, que abre a ficha do cliente diretamente.

    Pelo teclado, sem tirar o foco do campo: o primeiro resultado já vem
    destacado, as setas para cima/baixo mudam o destacado e Enter o
    escolhe (mesmo efeito de um clique). Enter antes de a busca terminar
    escolhe o primeiro resultado assim que ele chegar.
    """

    resultado_clicado = Signal(str, str)
    resultado_ativado = Signal(str, str)

    def __init__(
        self,
        controller: ClienteController,
        placeholder: str = "Nome, código ou telefone do cliente...",
        mostrar_pendente_confirmacao: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._mostrar_pendente_confirmacao = mostrar_pendente_confirmacao
        self._sequencia_busca = 0
        self._termo_em_busca = ""
        self._worker: BuscaClienteWorker | None = None

        self.campo_busca = QLineEdit()
        self.campo_busca.setPlaceholderText(placeholder)
        self.campo_busca.setMinimumHeight(38)
        self.campo_busca.textChanged.connect(self._agendar_busca)
        self.campo_busca.returnPressed.connect(self._enter_no_campo)
        self.campo_busca.installEventFilter(self)
        self._termo_exibido: str | None = None  # termo cujos resultados estão na lista
        self._escolher_ao_chegar = False

        self._timer_debounce = QTimer(self)
        self._timer_debounce.setSingleShot(True)
        self._timer_debounce.setInterval(_INTERVALO_DEBOUNCE_MS)
        self._timer_debounce.timeout.connect(self._executar_busca)

        self.lista_resultados = QListWidget()
        self.lista_resultados.itemClicked.connect(self._item_clicado)
        self.lista_resultados.itemDoubleClicked.connect(self._item_ativado)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.campo_busca)
        layout.addWidget(self.lista_resultados)

    def focar_campo(self) -> None:
        """Move o foco do teclado para o campo de busca (ex.: ao voltar para esta página)."""
        self.campo_busca.setFocus()

    def refazer_busca(self) -> None:
        """Repete a última busca (ex.: após reabrir/editar um cliente já listado)."""
        self._executar_busca()

    def _agendar_busca(self) -> None:
        self._escolher_ao_chegar = False
        self._timer_debounce.start()

    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 (nome exigido pelo Qt)
        """Setas para cima/baixo no campo de busca andam pela lista de resultados."""
        if objeto is self.campo_busca and evento.type() == QEvent.Type.KeyPress:
            passo = {Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(evento.key())
            if passo is not None and self.lista_resultados.count():
                linha = max(0, min(self.lista_resultados.count() - 1, self.lista_resultados.currentRow() + passo))
                self.lista_resultados.setCurrentRow(linha)
                return True
        return super().eventFilter(objeto, evento)

    def _enter_no_campo(self) -> None:
        termo = self.campo_busca.text().strip()
        if not termo:
            return
        if termo != self._termo_exibido:
            # A lista ainda é de uma digitação anterior: busca já e escolhe ao chegar.
            self._timer_debounce.stop()
            self._executar_busca()
            self._escolher_ao_chegar = True
            return
        item = self.lista_resultados.currentItem() or self.lista_resultados.item(0)
        if item is not None:
            self._item_clicado(item)

    def _executar_busca(self) -> None:
        termo = self.campo_busca.text().strip()
        self.lista_resultados.clear()
        self._termo_exibido = None
        if not termo:
            return

        self._sequencia_busca += 1
        self._termo_em_busca = termo
        worker = BuscaClienteWorker(self._controller, termo, self._sequencia_busca, self)
        worker.resultado_pronto.connect(self._exibir_resultados)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _exibir_resultados(self, resultados: list[ClienteBusca], sequencia: int) -> None:
        if sequencia != self._sequencia_busca:
            return  # resultado de uma busca já superada por uma digitação mais recente

        self.lista_resultados.clear()
        self._termo_exibido = self._termo_em_busca
        escolher = self._escolher_ao_chegar
        self._escolher_ao_chegar = False
        if not resultados:
            self.lista_resultados.addItem("Nenhum cliente encontrado.")
            return

        for resultado in resultados:
            texto = resultado.nome_principal
            if resultado.nome_alternativo_encontrado:
                texto = f"{resultado.nome_principal} ({resultado.nome_alternativo_encontrado})"
            pendente = self._mostrar_pendente_confirmacao and not resultado.confirmado
            if pendente:
                texto += "  [pendente de confirmação]"
            item = QListWidgetItem(texto)
            item.setData(Qt.ItemDataRole.UserRole, (resultado.id, resultado.nome_principal))
            if pendente:
                item.setForeground(QColor("red"))
            self.lista_resultados.addItem(item)

        self.lista_resultados.setCurrentRow(0)
        if escolher:
            self._item_clicado(self.lista_resultados.item(0))

    def _item_clicado(self, item: QListWidgetItem) -> None:
        dados = item.data(Qt.ItemDataRole.UserRole)
        if not dados:
            return  # item de mensagem ("Nenhum cliente encontrado."), sem cliente associado
        self.resultado_clicado.emit(*dados)

    def _item_ativado(self, item: QListWidgetItem) -> None:
        dados = item.data(Qt.ItemDataRole.UserRole)
        if not dados:
            return
        self.resultado_ativado.emit(*dados)


def desligar_botao_padrao(dialogo: QWidget) -> None:
    """Impede que Enter acione um botão qualquer de um diálogo.

    Num ``QDialog``, Enter dentro de um campo de texto aciona o "botão
    padrão" — que o Qt escolhe sozinho entre os botões (podia ser o
    "Fechar"). Com isso desligado, Enter só faz o que cada campo ligou
    explicitamente (``returnPressed``): escolher o cliente, salvar a
    compra, confirmar o pagamento.
    """
    for botao in dialogo.findChildren(QPushButton):
        botao.setAutoDefault(False)
        botao.setDefault(False)


def _mover_foco(widget: QWidget, para_frente: bool) -> None:
    """Passa o foco para o próximo (ou anterior) campo da janela, como o Tab faz."""
    atual = widget
    for _ in range(200):  # a cadeia de foco é circular: um limite só por segurança
        atual = atual.nextInFocusChain() if para_frente else atual.previousInFocusChain()
        if atual is widget:
            return
        if widget.isAncestorOf(atual):
            continue  # partes internas do próprio campo (ex.: o texto da data)
        if (
            atual.focusPolicy() & Qt.FocusPolicy.TabFocus
            and atual.isVisible()
            and atual.isEnabled()
            and atual.window() is widget.window()
        ):
            atual.setFocus(Qt.FocusReason.TabFocusReason if para_frente else Qt.FocusReason.BacktabFocusReason)
            return


class _FiltroTeclado(QObject):
    """Enter num botão selecionado aciona o botão; Tab num campo de data sai
    do campo (em vez de andar entre dia, mês e ano)."""

    def eventFilter(self, objeto, evento) -> bool:  # noqa: N802 (nome exigido pelo Qt)
        if evento.type() != QEvent.Type.KeyPress:
            return False
        tecla = evento.key()
        if isinstance(objeto, QPushButton) and tecla in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if objeto.isEnabled():
                objeto.click()
            return True
        if isinstance(objeto, QDateEdit) and tecla in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            para_frente = tecla == Qt.Key.Key_Tab and not (evento.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            _mover_foco(objeto, para_frente)
            return True
        return False


def preparar_para_teclado(janela: QWidget) -> None:
    """Deixa uma janela utilizável só com o teclado.

    - Enter aciona o botão que estiver selecionado (Espaço também, como
      sempre) — mas só ele: Enter num campo de texto continua fazendo só o
      que o campo ligou (ver :func:`desligar_botao_padrao`);
    - Tab sai do campo de Observações (antes ficava preso nele, inserindo
      espaçamento no texto) e do campo de data de uma vez só.

    Chame depois de montar todos os campos e botões da janela.
    """
    filtro = _FiltroTeclado(janela)
    # Referência guardada na janela: sem ela o Python descarta o filtro e ele
    # para de funcionar em silêncio.
    janela._filtro_teclado = filtro  # type: ignore[attr-defined]
    for botao in janela.findChildren(QPushButton):
        botao.installEventFilter(filtro)
    for campo_data in janela.findChildren(QDateEdit):
        campo_data.installEventFilter(filtro)
    for campo_texto in janela.findChildren(QTextEdit):
        campo_texto.setTabChangesFocus(True)

