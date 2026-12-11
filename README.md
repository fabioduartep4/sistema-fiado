# Sistema de Gestão de Fiado

Programa desktop (Windows) para controlar as contas de fiado do mercado:
cadastro de clientes, compras, pagamentos, saldos, lembretes por WhatsApp
e importação automática das vendas a prazo a partir dos XMLs de NF-e.
Vários computadores da loja usam o mesmo banco PostgreSQL pela rede.

Feito em Python com PySide6 (interface) e PostgreSQL (dados).

---

## Como funciona

### Perfis de usuário

- **Administrador**: acesso a tudo.
- **Funcionário**: só a tela **Clientes** e o botão **+ Novo Lançamento**.
  Em Clientes ele busca pelo nome e só vê o saldo ao abrir a ficha do
  cliente.

### Telas

| Tela | O que faz |
|---|---|
| **Início** | Resumo do dia: total em aberto, vendas do dia (total e lista de cada venda), recebidos do dia, clientes, vendas dos últimos 7 dias, movimentações recentes e quem mais comprou no mês. Escolha uma **data** no topo para ver as vendas e os recebimentos daquele dia; **Atualizar** recarrega tudo e procura XMLs novos. |
| **Clientes** | Busca (por nome, código ou telefone) e lista de clientes com saldo, limite e situação. Filtros: Com saldo, Em atraso, Acima do limite. Botão **+ Novo Cliente**. Duplo clique ou Enter abre a ficha. |
| **Ficha do Cliente** | Saldo, limite e disponível; extrato na tela (compras em aberto com data, hora e valor, a mais recente em cima; no papel sai da mais antiga para a mais nova). Botões: + Nova Compra, Receber Pagamento, Enviar Lembrete, Imprimir Extrato, Histórico, Ver Produtos (compras vindas de XML), Editar Cliente e Excluir Conta. |
| **Histórico do cliente** | Aberto pelo botão Histórico da ficha, em duas abas, do mais novo para o mais antigo: **Pagamentos** (abre nesta; reimprimir comprovante e detalhes/estorno) e **Compras** (ver produtos das vindas de XML). |
| **Saldos** | Situação das contas: total em aberto, clientes acima do limite, clientes com maior atraso (com **Lembretes em lote**), evolução de vendas dos últimos 6 meses, maiores saldos e a lista de todos os clientes com saldo, com busca e exportação para CSV/Excel. |
| **Histórico** | Vendas e recebimentos (com filtro de período, cliente e tipo), alterações feitas no sistema e log de erros. Cada tabela traz as 200 linhas mais recentes; **Carregar mais** traz as seguintes. |
| **Backups** | Pasta de backup, backup manual e restauração. |
| **Configurações** | Modo de data padrão, tema claro/escuro, pasta dos XMLs, importação de XML, clientes duplicados, usuários e juros por atraso. |

O botão **+ Novo Lançamento**, no topo de todas as telas, abre direto
**Compra** ou **Pagamento**.

### Regras de negócio

- **Compra**: lança um valor na conta do cliente. A data sugerida é o
  **dia anterior** ou o **dia atual** (escolhido em Configurações), e
  sempre pode ser alterada. Aceita uma observação opcional, que aparece
  junto da compra na ficha do cliente.
- **Pagamento**, de dois jeitos:
  - **Marcando as contas** que o cliente quer pagar (ou "Selecionar
    todas"): o valor a receber é a soma delas e só elas são quitadas, em
    qualquer ordem. Alterar o valor desmarca as contas.
  - **Digitando o valor**, sem marcar nada: quita as compras **mais
    antigas primeiro**. Se o valor acabar no meio de uma compra, ela é
    quitada e o que faltou vira uma nova compra chamada **"Resto"**.

  Um pagamento pode ser estornado pelo Histórico do cliente (duplo clique
  no pagamento, ou "Detalhes / Estornar").
- **Crédito (saldo positivo)**: o cliente pode pagar mais do que deve, ou
  pagar sem dever nada (o sistema pede confirmação). A sobra fica como
  **crédito** e abate sozinha as próximas compras, à mão ou do XML. O
  crédito aparece em verde na ficha e na lista de Clientes.
- **Juros por atraso** (liga e desliga em Configurações > Juros por atraso;
  começa desligado): por compra, a partir da data dela. Ao completar o
  prazo (padrão **45 dias**): multa (padrão **5%**); a cada **7 dias**
  depois, mais um acréscimo (padrão **1%**) sobre o valor já com juros. O
  prazo e as duas porcentagens são alterados na mesma tela. Ao ligar, os
  juros já valem desde a data de cada compra (contas antigas entram com
  juros na hora). Aparecem escritos como "juros por atraso" na ficha, no
  extrato, no recebimento e no lembrete. Um pagamento parcial abate a
  compra e os juros na mesma proporção, e o "Resto" continua contando da
  data original. Ao receber, o Administrador pode **dispensar os juros**.
- **Limite de fiado**: opcional, por cliente. Quem passa do limite aparece
  em destaque no Início e em Clientes.
- **Atraso**: cliente com compra em aberto há mais de 30 dias (o número de
  dias pode ser alterado nas telas Saldos e Clientes).
- **Exclusão**: nada é apagado de verdade; clientes e usuários excluídos
  só ficam inativos, e toda alteração fica registrada no Histórico. Ao
  excluir um cliente que ainda deve, o sistema avisa o valor antes.
- **Dois computadores na mesma conta**: receber e estornar travam a
  conta do cliente enquanto gravam; se dois computadores fizerem
  isso ao mesmo tempo, o segundo espera o primeiro e enxerga a conta já
  atualizada.
- **Vendas do dia**: contam as compras com aquela data. Não entram contas
  "Resto" (são sobra de pagamento, não venda nova) nem compras de clientes
  excluídos.

### Importação de XML de NF-e

Em **Configurações**, escolha a pasta onde o emissor de notas grava os
XMLs. Ao abrir o sistema (ou em **Importar XMLs Agora**), ele procura notas
de **venda a prazo pagas com Crédito Loja** que ainda não foram importadas
e pergunta a qual cliente cada uma pertence (ou cria um cliente novo,
marcado como "pendente de confirmação"). Antes de criar um cliente novo, o
sistema mostra os já cadastrados com nome parecido (erro de digitação,
nome incompleto, apelido) para vincular a um deles, e no fim pede
confirmação com a lista dos clientes que serão criados. Só a parte da nota paga no fiado
vira compra. No Histórico, essas vendas aparecem com a data e a hora de
emissão da nota. Os produtos da nota podem ser vistos pela ficha do
cliente.

### Notificações (sininho)

O Administrador vê no sininho, no alto da janela, o que os Funcionários
fizeram à mão: compras lançadas, recebimentos, estornos e cadastro,
edição ou exclusão de clientes. O número em vermelho são as novas; abrir a
lista marca como lidas. Importações de XML não entram.

### Lembrete por WhatsApp

Na ficha de qualquer cliente com saldo, **Enviar Lembrete** abre o
WhatsApp com a mensagem pronta para revisar e enviar:

- **Acima do limite** → avisa que passou do limite combinado.
- **Em atraso** → avisa do atraso, cita o último pagamento e o total da conta.
- **Em dia** → só informa o total da conta.

**Em lote**: na tela Saldos, na seção "Clientes com Maior Atraso", o botão
**Lembretes em lote** lista os clientes em atraso com telefone, deixa
marcar quem vai receber e abre a conversa de cada um, um por vez, com a
mesma mensagem acima (editável). O envio em si é feito por você no
WhatsApp — o programa não envia sozinho.

### Impressão

Feita para impressora térmica de **80 mm** (ex.: Elgin i9), sempre com
pré-visualização antes:

- **Extrato**: nome, telefone, compras em aberto (data, hora e valor) e
  total. A hora é a de emissão da nota (compras de XML) ou a do
  lançamento (compras feitas à mão).
- **Comprovante de pagamento**: oferecido ao registrar um pagamento. Pode
  ser reimpresso depois pelo Histórico do cliente (sai marcado como
  "2ª VIA"; pagamento estornado não pode ser reimpresso).

### Backup

- **Automático**: uma vez por dia. Sem o agendamento do servidor (abaixo),
  quem faz é o primeiro computador que abre o sistema no dia — e o arquivo
  fica no disco dele, então os backups acabam espalhados pelas máquinas.
- **Agendado no servidor (recomendado)**: no computador onde o banco fica,
  rode uma vez o **`instalar_backup_agendado.bat`** (está na pasta do
  sistema) e escolha um horário. O Windows passa a rodar o
  `BackupAgendado.exe` todo dia nesse horário — ou assim que o computador
  ligar, se estava desligado —, sem ninguém abrir o sistema. Os outros
  computadores param de fazer o backup automático; se o agendamento ficar
  mais de 2 dias sem rodar, eles reassumem e a tela Backups avisa em
  vermelho. Para desinstalar: `instalar_backup_agendado.bat remover`.
- **Manual** e **restauração**: na tela Backups.
- Usa `pg_dump` e `psql`, que precisam estar instalados (vêm com o
  PostgreSQL) e no PATH do computador.

**Cópia na nuvem (Google Drive)** — opcional, configurada por computador:

1. Instale o **Google Drive para computador** numa máquina da loja e entre
   com a sua conta. Ele cria uma unidade/pasta no Windows (ex.: `G:\Meu Drive`).
2. Crie uma pasta dentro dela (ex.: `G:\Meu Drive\Backups Fiado`).
3. No sistema, em **Backups > Escolher Pasta do Google Drive**, selecione
   essa pasta.

A partir daí, todo backup feito nesse computador (o automático do dia e os
manuais) é copiado para a pasta, e o Google Drive envia para a nuvem. Ficam
guardados os **30 mais recentes**; os mais antigos são apagados da pasta. Se
o backup do dia tiver sido feito por outro computador, o que tem a pasta da
nuvem manda um mesmo assim. A tela Backups mostra quando foi a última cópia
— ou o erro, se ela falhou (o backup local é feito do mesmo jeito).

Com o backup agendado no servidor, o ideal é configurar a pasta do Google
Drive **no próprio servidor**: abra o sistema lá uma vez e escolha a pasta
em Backups. Daí em diante o backup do dia sai e vai para a nuvem sozinho.

O sistema só copia para a pasta: quem envia para a nuvem é o aplicativo do
Google, que precisa estar aberto e conectado. Para restaurar, baixe o
arquivo do Drive e use **Restaurar Backup**. A configuração fica em
`app/config_local.json`, ao lado dos backups e dos logs.

### Atalhos de teclado

| Atalho | Ação |
|---|---|
| `F2` | Lançar compra (de qualquer tela; na ficha, para aquele cliente) |
| `F3` | Receber pagamento (de qualquer tela; na ficha, para aquele cliente) |
| `Ctrl+N` | Novo cliente |
| `Ctrl+F` | Buscar cliente |
| `Ctrl+Q` | Sair |
| `Enter` na busca de cliente | Escolhe o primeiro resultado (setas ↑ ↓ mudam o escolhido) |
| `Enter` no valor | Salva a compra / confirma o pagamento |
| Setas ↑ ↓ na busca da tela Clientes | Andam pela lista |
| `Enter` na tela Clientes | Abre a ficha do cliente |
| `Enter` num botão selecionado | Aciona o botão |
| `Espaço` na lista de contas (Receber) | Marca/desmarca a conta |
| `Esc` | Fecha a janela |

Adicionar Compra e Receber Conta já abrem com o cursor no campo certo, para
lançar sem usar o mouse.

---

## Como rodar

### Requisitos

- Windows com **Python 3.13**.
- Um servidor **PostgreSQL** acessível pela rede (pode ser o próprio
  computador, para testes).

### 1. Instalar as dependências

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configurar a conexão com o banco

Copie `.env.example` para `.env` e preencha com os dados do servidor:

```
DB_HOST=192.168.0.10
DB_PORT=5432
DB_NAME=fiado_db
DB_USER=fiado_user
DB_PASSWORD=sua_senha
BACKUP_DIR=./app/backups
LOG_DIR=./app/logs
```

Se o servidor PostgreSQL for novo, rode `preparar_banco.bat` uma vez: ele
lê o `.env`, pede a senha do usuário `postgres` e cria o usuário, o banco e
o schema que faltarem. As tabelas são criadas e atualizadas sozinhas quando
o sistema abre.

### 3. Criar o primeiro usuário administrador

```bash
python -m app.scripts.criar_usuario_admin
```

Os próximos usuários são criados pelo próprio sistema, em Configurações.

### 4. Abrir o sistema

```bash
python -m app.main
```

Se não conectar, confira o `.env` e o arquivo `app/logs/erros.log`.

---

## Instalar nos computadores da loja (.exe)

Assim os computadores não precisam ter Python.

1. Num computador Windows com Python 3.13, dê duplo clique em
   **`build_exe.bat`**. Ele instala tudo e gera a pasta
   `dist\SistemaFiado`.
2. Copie a pasta **`dist\SistemaFiado` inteira** para cada computador.
3. Em cada um, coloque um `.env` dentro dessa pasta (os dados costumam ser
   os mesmos em todos, já que apontam para o mesmo servidor).
4. Servidor novo: rode `preparar_banco.bat` e depois
   `CriarUsuarioAdmin.exe` para criar o primeiro login. Isso é feito uma
   vez por servidor, não por computador.
   No servidor, rode também `instalar_backup_agendado.bat`, para o backup
   diário sair sozinho (ver "Backup").
5. Abra o **`SistemaFiado.exe`**.

### Atualizar um computador que já tem o sistema

**Não cole a pasta nova por cima da antiga** — isso mistura arquivos de
versões diferentes e o programa para de abrir.

1. Gere a versão nova com `build_exe.bat` (ou copie a pasta
   `dist\SistemaFiado` já gerada para o computador).
2. Feche o sistema nesse computador.
3. Dentro da pasta nova, rode **`atualizar_instalacao.bat`** e informe a
   pasta onde o sistema está instalado. Ele troca os programas e mantém o
   `.env` e a pasta `app` (backups e logs).
4. Abra o sistema e confira o **número da versão**, que aparece na tela de
   login e embaixo do botão Sair. O número fica em `app/versao.py`.

#### Atualizar pela internet (`atualizar.bat`)

Quando a versão nova já está publicada no GitHub, não é preciso copiar
nada: feche o sistema e rode o **`atualizar.bat`** que fica na pasta
instalada. Ele consulta a última versão publicada, compara com a instalada
(arquivo `versao.txt`), baixa, confere se o arquivo chegou inteiro e troca
os programas, mantendo o `.env` e a pasta `app`. Se a troca falhar no
meio, a versão anterior é colocada de volta.

Numa instalação antiga, que ainda não tem o atualizador, basta copiar o
`atualizar.bat` e o `atualizar.ps1` para dentro da pasta do sistema.

Para publicar uma versão: aumente o número em `app/versao.py`, gere o
`.exe` com `build_exe.bat`, compacte a pasta `dist\SistemaFiado` em
`SistemaFiado.zip` e crie no GitHub uma *Release* com a tag `vX.Y.Z` (o
mesmo número) e esse `.zip` anexado. O `.env` nunca vai no pacote.

Se o Windows bloquear o `CriarUsuarioAdmin.exe`, rode
`criar_admin_emergencia.sql` no banco (pelo `psql` ou pgAdmin). Ele cria o
usuário `admin` com senha `admin123`; troque a senha logo depois, em
Configurações > Usuários.

---

## Testes

```bash
pip install -r requirements-test.txt
pytest
```

Por padrão rodam só os testes que não usam o banco. Para rodar também os
testes de integração:

```powershell
$env:RODAR_TESTES_INTEGRACAO="1"; pytest
```

Os testes de integração **nunca gravam no banco da loja**: usam um banco
separado no mesmo servidor, com o nome do banco do `.env` mais `_teste`
(ex.: `fiado_db_teste`), criado sozinho na primeira vez. Se por algum
motivo o alvo não for um banco de testes, eles abortam antes de gravar.
