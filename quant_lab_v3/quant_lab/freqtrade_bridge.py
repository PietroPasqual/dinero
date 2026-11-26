"""Ponte estritamente SOMENTE LEITURA para a REST API do Freqtrade (127.0.0.1).

Regras de segurança:
- Apenas endpoints GET de leitura (/status, /profit, /balance, /whitelist).
- Nunca expõe métodos para abrir, alterar ou cancelar ordens, nem alterar config.
- Credenciais lidas exclusivamente de variáveis de ambiente (nunca hardcoded ou logadas).
- Bloqueia conexões fora de localhost/127.0.0.1 por padrão.
"""

from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.request
from dataclasses import dataclass


@dataclass(frozen=True)
class FreqtradeConfig:
    api_url: str
    username: str
    password: str
    allow_remote: bool = False

    @classmethod
    def from_env(cls) -> "FreqtradeConfig":
        return cls(
            api_url=os.environ.get("FREQTRADE_API_URL", "http://127.0.0.1:8080").rstrip("/"),
            username=os.environ.get("FREQTRADE_USERNAME", ""),
            password=os.environ.get("FREQTRADE_PASSWORD", ""),
            allow_remote=os.environ.get("FREQTRADE_ALLOW_REMOTE", "").lower() == "true",
        )


class FreqtradeReadOnlyBridge:
    """Cliente read-only para inspecionar um Freqtrade rodando em dry_run."""

    _ALLOWED_ENDPOINTS = frozenset({
        "/api/v1/status",
        "/api/v1/profit",
        "/api/v1/balance",
        "/api/v1/whitelist",
    })

    def __init__(self, config: FreqtradeConfig | None = None) -> None:
        self.config = config or FreqtradeConfig.from_env()
        self._validate_url(self.config.api_url, self.config.allow_remote)

    @staticmethod
    def _validate_url(url: str, allow_remote: bool) -> None:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("FREQTRADE_API_URL deve usar http:// ou https://.")
        host = (parsed.hostname or "").lower()
        if not allow_remote and host not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError(
                f"Bloqueado por segurança: host '{host}' não é localhost. "
                "Mantenha o Freqtrade em 127.0.0.1 (ou defina FREQTRADE_ALLOW_REMOTE=true)."
            )

    def _get(self, endpoint: str) -> dict | list:
        if endpoint not in self._ALLOWED_ENDPOINTS:
            raise PermissionError(f"Endpoint não permitido na ponte somente leitura: {endpoint}")
        if not self.config.username or not self.config.password:
            raise RuntimeError(
                "Defina FREQTRADE_USERNAME e FREQTRADE_PASSWORD nas variáveis de ambiente."
            )

        token = base64.b64encode(
            f"{self.config.username}:{self.config.password}".encode("utf-8")
        ).decode("ascii")
        req = urllib.request.Request(
            f"{self.config.api_url}{endpoint}",
            method="GET",
            headers={
                "Authorization": f"Basic {token}",
                "Accept": "application/json",
                "User-Agent": "quant-lab-v3-readonly/0.3",
            },
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def bot_status(self) -> dict | list:
        """Retorna trades abertos atuais (GET /api/v1/status)."""
        return self._get("/api/v1/status")

    def bot_profit(self) -> dict | list:
        """Retorna resumo de P&L de trades fechados (GET /api/v1/profit)."""
        return self._get("/api/v1/profit")

    def bot_balance(self) -> dict | list:
        """Retorna saldo por moeda (GET /api/v1/balance)."""
        return self._get("/api/v1/balance")

    def bot_whitelist(self) -> dict | list:
        """Retorna pares autorizados para negociação (GET /api/v1/whitelist)."""
        return self._get("/api/v1/whitelist")
