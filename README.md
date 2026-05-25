# scrum-risk-analyzer

Tool was made as part of a bachelor's thesis.  
A web-based tool for AI-assisted risk analysis of Scrum user stories. The tool uses a configurable LLM to identify new risks, evaluate changes to existing risks, and suggest mitigation strategies — all within the context of a project's documentation and risk register.

## structure

Prototype folder - contains full codebase for scrum risk anaylzer  
Experiment data folder - contains all bachleror thesis input data, experiment result data

## Features

- **LLM-agnostic** — works with any OpenAI-compatible API
- **Project context** — attach project documentation and a risk register to improve analysis quality
- **Human-in-the-loop** — results are shown for review and editing before being saved, in accordance with ISO 42001
- **Analysis history** — all approved analyses are stored per project and can be reviewed or exported as JSON
- **REST API** — all functionality is accessible via a documented REST API
- **Secure** — passwords hashed with bcrypt, API keys encrypted at rest with Fernet, JWT authentication via httpOnly cookies

## Technology Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python, FastAPI |
| Database | SQLite (aiosqlite) |
| Frontend | Vanilla HTML/CSS/JavaScript |
| LLM | OpenAI Python SDK (any compatible endpoint) |
| Auth | JWT (python-jose), bcrypt |
| Encryption | cryptography (Fernet) |
| Deployment | Docker |

## Prerequisites

- Python 3.11+
- An OpenAI-compatible API key and endpoint

## Quick Start

```bash
# 1. Clone the repository
git clone https://github.com/your-username/scrum-risk-analyzer.git
cd scrum-risk-analyzer

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set up environment variables
cp .env.example .env
# Edit .env and fill in SECRET_KEY and FERNET_KEY (see instructions inside)

# 4. Run the application
uvicorn main:app --reload
```

Open [http://localhost:8000](http://localhost:8000) in your browser.

## Environment Variables

Copy `.env.example` to `.env` and fill in the values:

| Variable | Description | How to generate |
|----------|-------------|-----------------|
| `SECRET_KEY` | JWT signing key | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `FERNET_KEY` | API key encryption key | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
