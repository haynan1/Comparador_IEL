# Comparador IEL

Aplicação Flask para comparar registros de contratos por CPF e identificar servidores que ultrapassaram a marca de 2 anos.

## Funcionalidades

- Upload de planilhas `.xlsx`, `.xls`, `.xlsm`, `.xlsb`, `.ods` e `.csv`.
- Mapeamento automático das colunas principais.
- Ajuste manual das colunas antes da comparação.
- Filtro por um ou mais valores da coluna `Status`, sem necessidade de usar Ctrl.
- Escolha da data de referência:
  - considerar somente até hoje;
  - considerar a data final da planilha;
  - escolher uma data de encerramento para contratos ativos.
- Identificação de CPFs duplicados.
- União de períodos sobrepostos para evitar contagem dobrada de dias.
- Painel de erros e avisos da análise.
- Histórico de comparações.
- Exportação em Excel e PDF para:
  - geral;
  - excedidos;
  - dentro do prazo.

## Campos esperados

A planilha deve conter colunas equivalentes a:

- CPF
- Nome
- Status
- Início
- Fim

O sistema aceita variações como `Inicio`, `Data Início`, `Servidor`, `Situação`, `CPF Servidor` e similares.

## Estrutura

```text
.
├── app.py
├── requirements.txt
├── README.md
├── .env.example
├── static/
│   ├── app.js
│   └── style.css
├── templates/
│   ├── base.html
│   ├── history.html
│   ├── result.html
│   ├── review.html
│   └── upload.html
├── uploads/
│   └── .gitkeep
└── exports/
    └── .gitkeep
```

## Como executar

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Depois acesse:

```text
http://127.0.0.1:5000
```

Para usar outra porta:

```powershell
$env:PORT="5001"
python app.py
```

## Variáveis de ambiente

Copie `.env.example` se quiser manter configurações locais:

```text
SECRET_KEY=troque-esta-chave-em-producao
PORT=5000
```

## Navegação

O sistema possui páginas separadas:

- Nova comparação
- Conferência de colunas
- Resultado da comparação
- Histórico

O resultado fica salvo em uma página própria. Recarregar essa página não executa a comparação novamente e não cria nova entrada no histórico.

## Dados gerados

Arquivos enviados, relatórios exportados e histórico local ficam nas pastas:

- `uploads/`
- `exports/`

Esses arquivos são ignorados pelo Git para evitar envio acidental de dados sensíveis ao GitHub.
