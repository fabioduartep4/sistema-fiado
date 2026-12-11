"""Telas de importação de XML de NF-e (PySide6).

``ImportarXmlDialog``: lista os XMLs de venda a prazo pendentes, permite
revisar/ajustar a quem cada um deve ser vinculado (cliente existente ou
"criar cliente novo") e confirma a importação em lote.

``ProdutosXmlDialog``: mostra os produtos de uma nota já importada, lidos
ao vivo do arquivo XML original (nunca duplicados no banco).
"""

from __future__ import annotations

from decimal import Decimal

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.config.logging_config import logger
from app.controllers.xml_importacao_controller import XmlImportacaoController
from app.services.auth_service import UsuarioAutenticado
from app.services.cliente_service import ClienteBusca
from app.services.xml_importacao_service import CandidatoImportacao, EscolhaImportacao
from app.utils.exceptions import ErroDeNegocio
from app.utils.formatacao import formatar_reais
from app.utils.icons import icone
from app.utils.nfe_parser import ProdutoXml
from app.utils.tabelas import ajustar_colunas, item_valor, preparar_linhas


class ObterProdutosWorker(QThread):
    """Busca os produtos de uma nota fiscal em segundo plano, fora da thread da UI.

    A busca do arquivo certo entre todos os XMLs da pasta configurada
    pode demorar quando há muitas notas — rodar isso na thread da UI
    travaria a interface até terminar.
    """

    produtos_prontos = Signal(list)
    erro_ocorrido = Signal(str)
    progresso = Signal(int, int)

    def __init__(
        self, controller: XmlImportacaoController, chave: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._chave = chave

    def run(self) -> None:  # noqa: D102 (documentado na classe)
        try:
            produtos = self._controller.obter_produtos(self._chave, progresso=self.progresso.emit)
        except (ErroDeNegocio, ValueError) as exc:
            self.erro_ocorrido.emit(str(exc))
        except Exception:
            logger.exception("Falha ao ler os produtos do XML de chave '%s'.", self._chave)
            self.erro_ocorrido.emit("Não foi possível ler os produtos do XML.")
        else:
            self.produtos_prontos.emit(produtos)


class BotaoVerProdutos(QPushButton):
    """Botão "Ver Produtos" de uma compra vinda de XML.

    Quem usa só informa a chave da nota da compra selecionada
    (:meth:`definir_chave`); o botão cuida de buscar os produtos em segundo
    plano (:class:`ObterProdutosWorker`), mostrar o progresso no próprio
    texto e abrir o :class:`ProdutosXmlDialog`.
    """

    _TEXTO = "Ver Produtos"

    def __init__(self, controller: XmlImportacaoController, parent: QWidget | None = None) -> None:
        super().__init__(self._TEXTO, parent)
        self.setIcon(icone("FILE_INVOICE"))
        self.setEnabled(False)
        self._controller = controller
        self._chave: str | None = None
        self._worker: ObterProdutosWorker | None = None
        self.clicked.connect(self._buscar)

    def definir_chave(self, chave: str | None) -> None:
        """Chave da nota da compra selecionada (``None`` = compra sem XML/nada selecionado)."""
        self._chave = chave or None
        if self._worker is None:
            self.setEnabled(self._chave is not None)

    def _janela_aberta(self) -> bool:
        # A busca pode terminar depois de a janela ser fechada (pasta com
        # muitos XMLs demora): aí não se mexe em mais nada nem se abre diálogo.
        return self.window().isVisible()

    def _buscar(self) -> None:
        if self._chave is None:
            return
        self.setEnabled(False)
        self.setText("Carregando produtos...")

        # Sem parent: a QThread não fica presa ao ciclo de vida da janela
        # (evita o crash de "destruir thread ainda em execução" se a janela
        # for fechada no meio da busca).
        worker = ObterProdutosWorker(self._controller, self._chave)
        worker.produtos_prontos.connect(self._exibir)
        worker.erro_ocorrido.connect(self._erro)
        worker.progresso.connect(self._progresso)
        worker.finished.connect(self._finalizar)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _progresso(self, atual: int, total: int) -> None:
        if self._janela_aberta():
            self.setText(f"Verificando {atual}/{total}...")

    def _finalizar(self) -> None:
        self._worker = None
        self.setText(self._TEXTO)
        self.setEnabled(self._chave is not None)

    def _exibir(self, produtos: list) -> None:
        if self._janela_aberta():
            ProdutosXmlDialog(produtos, self.window()).exec()

    def _erro(self, mensagem: str) -> None:
        if self._janela_aberta():
            QMessageBox.warning(self.window(), "Não foi possível abrir os produtos", mensagem)


class _ListarCandidatosWorker(QThread):
    """Varre a pasta de XMLs e lista os candidatos pendentes, fora da thread da UI.

    Faz o parse de cada XML e uma consulta ao banco por candidato — com
    muitos arquivos na pasta, rodar isso na thread da UI trava a interface
    até terminar (mesmo motivo do ``ObterProdutosWorker``).
    """

    candidatos_prontos = Signal(list)
    erro_ocorrido = Signal(str)
    progresso = Signal(int, int)

    def __init__(self, controller: XmlImportacaoController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = controller

    def run(self) -> None:  # noqa: D102 (documentado na classe)
        try:
            candidatos = self._controller.listar_candidatos(progresso=self.progresso.emit)
        except (ErroDeNegocio, ValueError) as exc:
            self.erro_ocorrido.emit(str(exc))
        except Exception:
            logger.exception("Falha ao listar candidatos de importação de XML.")
            self.erro_ocorrido.emit("Não foi possível varrer a pasta de XMLs configurada.")
        else:
            self.candidatos_prontos.emit(candidatos)


class _ImportarWorker(QThread):
    """Confirma a importação em lote, fora da thread da UI (mesmo motivo acima)."""

    importacao_concluida = Signal(list)
    erro_ocorrido = Signal(str)

    def __init__(
        self,
        controller: XmlImportacaoController,
        escolhas: list[EscolhaImportacao],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._controller = controller
        self._escolhas = escolhas

    def run(self) -> None:  # noqa: D102 (documentado na classe)
        try:
            resultados = self._controller.importar(self._escolhas)
        except (ErroDeNegocio, ValueError) as exc:
            self.erro_ocorrido.emit(str(exc))
        except Exception:
            logger.exception("Falha ao confirmar importação de XMLs.")
            self.erro_ocorrido.emit("Não foi possível concluir a importação.")
        else:
            self.importacao_concluida.emit(resultados)


class ProdutosXmlDialog(QDialog):
    """Mostra os produtos de uma nota fiscal (lidos ao vivo do XML original)."""

    def __init__(self, produtos: list[ProdutoXml], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Produtos da Nota Fiscal")
        self.setMinimumSize(420, 320)

        tabela = QTableWidget(len(produtos), 3)
        tabela.setHorizontalHeaderLabels(["Produto", "Quantidade", "Valor"])
        tabela.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        ajustar_colunas(tabela, 0)  # Produto

        for linha, produto in enumerate(produtos):
            tabela.setItem(linha, 0, QTableWidgetItem(produto.nome))
            tabela.setItem(linha, 1, QTableWidgetItem(str(produto.quantidade)))
            tabela.setItem(linha, 2, item_valor(formatar_reais(produto.valor)))

        botao_fechar = QPushButton("Fechar")
        botao_fechar.setIcon(icone("X"))
        botao_fechar.setMinimumHeight(38)
        botao_fechar.clicked.connect(self.accept)

        layout = QVBoxLayout()
        layout.addWidget(tabela)
        layout.addWidget(botao_fechar)
        self.setLayout(layout)


def _rotulo_cliente(cliente: ClienteBusca) -> str:
    """Como um cliente cadastrado aparece nas escolhas da importação."""
    rotulo = f"{cliente.nome_principal} (cód. {cliente.id_visivel})"
    if cliente.nome_alternativo_encontrado:
        rotulo += f" — também chamado {cliente.nome_alternativo_encontrado}"
    return rotulo


class ClienteParecidoDialog(QDialog):
    """Antes de criar um cliente novo pela importação, mostra os já
    cadastrados com nome parecido, para não criar uma conta repetida.

    Depois de ``exec()``: ``cliente_escolhido`` é o cliente a vincular
    (``None`` = criar o cliente novo mesmo assim); se o diálogo foi
    cancelado (``exec()`` devolve 0), a importação inteira não acontece.
    """

    def __init__(
        self,
        nome_cliente_xml: str,
        quantidade_notas: int,
        total: str,
        parecidos: list[ClienteBusca],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.cliente_escolhido: ClienteBusca | None = None
        self._parecidos = parecidos

        self.setWindowTitle("Já existe cliente parecido?")
        self.setMinimumWidth(520)

        texto_notas = "1 nota" if quantidade_notas == 1 else f"{quantidade_notas} notas"
        explicacao = QLabel(
            f"O XML traz o nome <b>{nome_cliente_xml}</b> ({texto_notas}, {total}), "
            "que ia virar um <b>cliente novo</b>.<br><br>"
            "Estes clientes já cadastrados têm nome parecido. Se for um deles, "
            "selecione e clique em <b>Vincular</b>:"
        )
        explicacao.setWordWrap(True)

        self._lista = QListWidget()
        for cliente in parecidos:
            self._lista.addItem(QListWidgetItem(_rotulo_cliente(cliente)))
        self._lista.setCurrentRow(0)
        self._lista.itemDoubleClicked.connect(lambda _item: self._vincular())

        botao_vincular = QPushButton("Vincular ao selecionado")
        botao_vincular.setIcon(icone("LINK"))
        botao_vincular.setMinimumHeight(42)
        botao_vincular.setProperty("importancia", "primaria")
        botao_vincular.setDefault(True)  # Enter vincula ao selecionado
        botao_vincular.clicked.connect(self._vincular)

        botao_criar = QPushButton("Criar cliente novo mesmo assim")
        botao_criar.setIcon(icone("USER_PLUS"))
        botao_criar.setMinimumHeight(38)
        botao_criar.setAutoDefault(False)
        botao_criar.clicked.connect(self._criar_novo)

        botao_cancelar = QPushButton("Cancelar importação")
        botao_cancelar.setIcon(icone("X"))
        botao_cancelar.setMinimumHeight(38)
        botao_cancelar.setAutoDefault(False)
        botao_cancelar.clicked.connect(self.reject)

        linha_botoes = QHBoxLayout()
        linha_botoes.addWidget(botao_cancelar)
        linha_botoes.addWidget(botao_criar)

        layout = QVBoxLayout(self)
        layout.addWidget(explicacao)
        layout.addWidget(self._lista)
        layout.addWidget(botao_vincular)
        layout.addLayout(linha_botoes)

    def _vincular(self) -> None:
        linha = self._lista.currentRow()
        if linha < 0:
            return
        self.cliente_escolhido = self._parecidos[linha]
        self.accept()

    def _criar_novo(self) -> None:
        self.cliente_escolhido = None
        self.accept()


class ImportarXmlDialog(QDialog):
    """Tela de revisão e importação em lote dos XMLs de venda a prazo pendentes."""

    def __init__(self, usuario_logado: UsuarioAutenticado, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._controller = XmlImportacaoController(usuario_logado)
        self._candidatos: list[CandidatoImportacao] = []
        self._combos: list[QComboBox] = []
        self._worker: QThread | None = None
        self._encerrado = False

        self.setWindowTitle("Importar XMLs (Venda a Prazo)")
        self.setMinimumSize(720, 440)

        self._tabela = QTableWidget(0, 4)
        self._tabela.setHorizontalHeaderLabels(["Nome no XML", "Valor", "Data", "Vincular a"])
        self._tabela.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        ajustar_colunas(self._tabela, 3)  # Vincular a
        # Altura de linha que cabe a caixa de escolha inteira (sem ela, o
        # texto da caixa saía cortado embaixo).
        self._tabela.verticalHeader().setDefaultSectionSize(44)

        self._label_status = QLabel()
        self._label_status.setWordWrap(True)

        self._botao_importar = QPushButton("Confirmar Importação")
        self._botao_importar.setIcon(icone("UPLOAD"))
        self._botao_importar.setMinimumHeight(42)
        self._botao_importar.setProperty("importancia", "primaria")
        self._botao_importar.clicked.connect(self._confirmar)

        self._botao_fechar = QPushButton("Fechar")
        self._botao_fechar.setIcon(icone("X"))
        self._botao_fechar.setMinimumHeight(38)
        self._botao_fechar.clicked.connect(self.reject)

        layout = QVBoxLayout()
        layout.addWidget(QLabel("XMLs de 'venda a prazo' pendentes de importação:"))
        layout.addWidget(self._tabela)
        layout.addWidget(self._label_status)
        layout.addWidget(self._botao_importar)
        layout.addWidget(self._botao_fechar)
        self.setLayout(layout)

        self._carregar()

    def _carregar(self) -> None:
        self._label_status.setText("Varrendo a pasta de XMLs configurada, aguarde...")
        self._botao_importar.setEnabled(False)

        # Sem parent (None): a varredura roda em segundo plano de verdade —
        # se o usuário fechar o diálogo antes de terminar (pasta com muitos
        # XMLs pode demorar bastante), a janela fecha na hora, sem travar
        # nem esperar a operação. A QThread não fica presa ao ciclo de vida
        # da janela, e os callbacks abaixo conferem ``self._encerrado``
        # antes de mexer em qualquer widget.
        worker = _ListarCandidatosWorker(self._controller)
        worker.candidatos_prontos.connect(self._candidatos_carregados)
        worker.erro_ocorrido.connect(self._erro_ao_carregar)
        worker.progresso.connect(self._atualizar_progresso_carregamento)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _atualizar_progresso_carregamento(self, atual: int, total: int) -> None:
        if self._encerrado:
            return
        self._label_status.setText(f"Verificando arquivo {atual} de {total}, aguarde...")

    def _candidatos_carregados(self, candidatos: list[CandidatoImportacao]) -> None:
        if self._encerrado:
            return

        self._candidatos = candidatos
        self._combos = []
        preparar_linhas(self._tabela, len(self._candidatos))

        if not self._candidatos:
            self._label_status.setText(
                "Nenhum XML novo de 'venda a prazo' encontrado na pasta configurada."
            )
            return

        self._botao_importar.setEnabled(True)
        self._label_status.setText(
            f"{len(self._candidatos)} XML(s) pendente(s). Revise o cliente de cada um antes de "
            "confirmar."
        )

        for linha, candidato in enumerate(self._candidatos):
            self._tabela.setItem(linha, 0, QTableWidgetItem(candidato.nome_cliente_xml))
            self._tabela.setItem(linha, 1, item_valor(formatar_reais(candidato.valor)))
            self._tabela.setItem(linha, 2, QTableWidgetItem(candidato.data.strftime("%d/%m/%Y")))

            combo = QComboBox()
            for cliente_candidato in candidato.candidatos_cliente:
                combo.addItem(_rotulo_cliente(cliente_candidato), userData=cliente_candidato.id)
            combo.addItem(icone("USER_PLUS"), "Criar cliente novo", userData=None)
            self._tabela.setCellWidget(linha, 3, combo)
            self._combos.append(combo)

    def _erro_ao_carregar(self, mensagem: str) -> None:
        if self._encerrado:
            return
        QMessageBox.warning(self, "Não foi possível listar os XMLs", mensagem)

    def _confirmar_clientes_novos(self) -> bool:
        """Confere cada nome que vai virar cliente novo antes de importar.

        Primeiro, para cada nome com clientes parecidos já cadastrados,
        pergunta se é um deles (e, se for, troca a escolha das linhas). Depois
        pede uma confirmação final com a lista dos clientes que serão criados.

        Returns:
            False se o usuário desistiu da importação.
        """
        # Linhas agrupadas pelo nome do XML: a importação cria um cliente só
        # por nome, então a pergunta também é uma só por nome.
        grupos: dict[str, list[int]] = {}
        for linha, combo in enumerate(self._combos):
            if combo.currentData() is None:
                nome = self._candidatos[linha].nome_cliente_xml
                grupos.setdefault(" ".join(nome.lower().split()), []).append(linha)

        nomes_novos = []
        for linhas in grupos.values():
            nome = self._candidatos[linhas[0]].nome_cliente_xml
            try:
                parecidos = self._controller.buscar_parecidos(nome)
            except Exception:
                logger.exception("Falha ao procurar clientes parecidos com %s.", nome)
                parecidos = []

            if parecidos:
                total = sum((self._candidatos[i].valor for i in linhas), Decimal("0"))
                dialogo = ClienteParecidoDialog(nome, len(linhas), formatar_reais(total), parecidos, self)
                if not dialogo.exec():
                    return False
                escolhido = dialogo.cliente_escolhido
                if escolhido is not None:
                    for linha in linhas:
                        combo = self._combos[linha]
                        indice = combo.findData(escolhido.id)
                        if indice < 0:
                            combo.insertItem(0, _rotulo_cliente(escolhido), userData=escolhido.id)
                            indice = 0
                        combo.setCurrentIndex(indice)
                    continue
            nomes_novos.append(nome)

        if not nomes_novos:
            return True
        lista = "\n".join(f"  • {nome}" for nome in nomes_novos)
        resposta = QMessageBox.question(
            self,
            "Criar clientes novos?",
            f"Esta importação vai criar {len(nomes_novos)} cliente(s) novo(s):\n\n{lista}\n\n"
            "Confirma? Se algum já tiver conta, clique em Não e escolha o cliente certo "
            "na coluna \"Vincular a\".",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return resposta == QMessageBox.StandardButton.Yes

    def _confirmar(self) -> None:
        if not self._candidatos:
            return
        if not self._confirmar_clientes_novos():
            return

        escolhas = [
            EscolhaImportacao(caminho_arquivo=candidato.caminho_arquivo, cliente_id=combo.currentData())
            for candidato, combo in zip(self._candidatos, self._combos)
        ]

        self._botao_importar.setEnabled(False)
        self._label_status.setText("Importando, aguarde...")

        worker = _ImportarWorker(self._controller, escolhas)
        worker.importacao_concluida.connect(self._importacao_concluida)
        worker.erro_ocorrido.connect(self._erro_ao_importar)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        worker.start()

    def _importacao_concluida(self, resultados: list) -> None:
        if self._encerrado:
            return
        novos = sum(1 for r in resultados if r.cliente_criado)
        QMessageBox.information(
            self,
            "Importação concluída",
            f"{len(resultados)} conta(s) importada(s). {novos} cliente(s) novo(s) criado(s) "
            "(pendentes de confirmação, destacados em vermelho na busca).",
        )
        self.accept()

    def _erro_ao_importar(self, mensagem: str) -> None:
        if self._encerrado:
            return
        self._botao_importar.setEnabled(True)
        self._label_status.setText(
            f"{len(self._candidatos)} XML(s) pendente(s). Revise o cliente de cada um antes de "
            "confirmar."
        )
        QMessageBox.warning(self, "Não foi possível importar", mensagem)

    def closeEvent(self, event) -> None:  # noqa: N802 (nome exigido pelo Qt)
        self._encerrado = True
        super().closeEvent(event)

    def accept(self) -> None:
        self._encerrado = True
        super().accept()

    def reject(self) -> None:
        self._encerrado = True
        super().reject()
