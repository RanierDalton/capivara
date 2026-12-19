# 01 — Configuração e os doze fatores

**Em uma frase:** o que muda entre ambientes fica fora do código, e o que precisa ser igual em todos fica travado dentro dele.

## O problema concreto

O Capivara usa uma chave mestra de criptografia, um pepper, a chave da API do LLM e a senha do banco. Nenhum desses valores pode ir para o git, e o repositório é público. Além disso, o Python do sistema é o 3.14, enquanto as bibliotecas de PDF e criptografia são mais seguras de usar no 3.12.

## O conceito

O *Twelve-Factor App* separa duas coisas:

- **Config:** o que varia por ambiente (URL do banco, credenciais). Vem de variáveis de ambiente.
- **Dependências:** o que tem de ser idêntico em todos (versão do Python e das bibliotecas). É declarado e travado no repositório.

Um teste prático para config: se o repositório virasse público agora, alguma credencial vazaria?

O `.env` é uma conveniência de desenvolvimento que simula variáveis de ambiente. Em produção, os segredos vêm de um cofre.

## Como foi aplicado aqui

`src/capivara/settings.py` concentra toda a configuração em uma classe do `pydantic-settings`:

```python
model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")
capivara_kek: SecretStr | None = None
```

Três decisões estão nessas linhas:

- **`env_ignore_empty`** (`src/capivara/settings.py:12`): `CAPIVARA_KEK=` vale como ausente. Sem isso, uma string vazia passaria por chave configurada.
- **`SecretStr`** (`src/capivara/settings.py:25`): o valor aparece como `**********` em `repr` e em log. A URL do banco carrega senha e por isso usa `repr=False`. O teste `test_segredos_nao_vazam_no_repr` cobre os dois casos.
- **Sem valor padrão para chaves de criptografia:** um padrão faria o sistema subir cifrando com uma chave conhecida por todos.

As versões são travadas em três lugares: `requires-python` em `pyproject.toml:5`, `.python-version` e `uv.lock`, que fixa até as dependências indiretas.

## Alternativas e por que não

- **`config.yaml` com tudo:** bom para dado que deve ser versionado, e é onde ficam as penalidades do score (`config/score_nda.yaml`). Ruim para segredo, porque alguém acaba fazendo commit dele.
- **`os.environ` espalhado:** funciona, mas o erro de variável ausente aparece no meio de uma requisição, e não há um lugar que liste o que o sistema precisa.
- **Usar o Python 3.14 do sistema:** economizaria uma instalação. O risco é uma biblioteca nativa sem binário pronto, que exigiria compilador na máquina.

## O que o mercado pergunta

**Onde ficam os segredos em produção?** Em um cofre (Secrets Manager, Key Vault, Vault), entregues ao processo na subida. Variável de ambiente é a interface, não o armazenamento.

**Qual a diferença entre `pyproject.toml` e `uv.lock`?** O primeiro declara o que o projeto aceita. O segundo registra exatamente o que foi resolvido, com hashes.

**Vazou uma chave no git. O que você faz?** Revoga a chave primeiro. Reescrever o histórico é secundário, porque clones e caches já têm o valor.

## Armadilhas do dia a dia

- Perder ou trocar a KEK torna todo contrato já gravado ilegível. Ela precisa de backup separado do banco.
- Um `.env` copiado para dentro de uma imagem Docker vai junto com a imagem.
- `localhost` pode resolver primeiro para IPv6. Neste projeto isso somava segundos a cada conexão no Windows, e por isso as URLs usam `127.0.0.1`.

## Para ir além

- [12factor.net](https://12factor.net/pt_br/): leia os fatores II (dependências) e III (configurações).
- Documentação do `pydantic-settings`: a seção sobre precedência das fontes.
- OWASP *Secrets Management Cheat Sheet*: ciclo de vida e rotação de segredos.
