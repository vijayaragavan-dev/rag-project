"""Local-only Task 12B harness: real backend + fake Auth/Storage/Gemini.

This file is not imported by the production app. It starts:
  - a local HTTP server exposing a minimal Supabase-compatible Auth/JWKS surface
  - the real FastAPI app with real database, RAG, retrieval and citation code
  - FakeStorage and a deterministic TextGenerator injected through app.state

No live Supabase or Gemini service is contacted.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import threading
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import Request
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from tests.fixtures.storage import FakeStorage

from app.auth.deps import AuthContextDep
from app.core.config import Settings
from app.db.claims import set_request_claims
from app.db.repositories.documents import DocumentRepository
from app.main import create_app
from app.rag.generation.gemini import GenerationResult
from app.services.ingestion import IngestionService

ORIGIN = "http://127.0.0.1:8091"
APP_DSN = os.environ["TEST_DATABASE_URL"]
ADMIN_DSN = os.environ["TEST_ADMIN_DATABASE_URL"]
WORKER_DSN = os.environ["TEST_WORKER_DATABASE_URL"]
SETTINGS = Settings(
    _env_file=None,
    app_env="test",
    database_url=APP_DSN,
    database_worker_url=WORKER_DSN,
    supabase_url=ORIGIN,
    supabase_jwt_issuer=f"{ORIGIN}/auth/v1",
    cors_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
)

_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_KID = "local-task12b-key"
_PUBLIC_JWK = dict(RSAAlgorithm.to_jwk(_PRIVATE_KEY.public_key(), as_dict=True))
_PUBLIC_JWK.update({"kid": _KID, "alg": "RS256", "use": "sig"})

# Test-only in-memory user store. Passwords are PBKDF2 hashes, never plaintext.
_USERS: dict[str, dict[str, str]] = {}


def _hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 120_000
    ).hex()
    return f"{salt}${digest}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt, digest = stored.split("$", 1)
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt), 120_000
        ).hex()
        return hmac.compare_digest(candidate, digest)
    except (ValueError, TypeError):
        return False


def seed_test_users() -> None:
    for email in ("local-a@example.com", "local-b@example.com"):
        _USERS[email] = {
            "password_hash": _hash_password("local-password"),
            "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"task12b:{email}")),
            "full_name": "Local Test User",
        }


async def _insert_auth_user(user_id: str) -> None:
    engine = create_async_engine(ADMIN_DSN)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text("insert into auth.users(id) values (:id) on conflict do nothing"),
                {"id": uuid.UUID(user_id)},
            )
    finally:
        await engine.dispose()


def _user_for(email: str, full_name: str = "") -> dict[str, Any]:
    return {
        "id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"task12b:{email}")),
        "aud": "authenticated",
        "role": "authenticated",
        "email": email,
        "app_metadata": {"provider": "email"},
        "user_metadata": {"full_name": full_name},
        "created_at": datetime.now(tz=UTC).isoformat(),
    }


def _token_for(email: str, full_name: str = "") -> str:
    now = datetime.now(tz=UTC)
    claims = {
        "iss": f"{ORIGIN}/auth/v1",
        "aud": "authenticated",
        "role": "authenticated",
        "sub": _user_for(email, full_name)["id"],
        "exp": int((now + timedelta(hours=1)).timestamp()),
        "iat": int(now.timestamp()),
        "jti": str(uuid.uuid4()),
        "email": email,
    }
    return jwt.encode(claims, _PRIVATE_KEY, algorithm="RS256", headers={"kid": _KID})


class FakeSupabaseHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args: object) -> None:
        return

    def _send(self, status: int, payload: Any) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header(
            "Access-Control-Allow-Headers",
            "authorization, content-type, x-client-info, apikey, x-supabase-api-version",
        )
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(200, {})

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/auth/v1/.well-known/jwks.json":
            self._send(200, {"keys": [_PUBLIC_JWK]})
            return
        if path == "/auth/v1/user":
            header = self.headers.get("Authorization", "")
            token = header.removeprefix("Bearer ")
            try:
                claims = jwt.decode(
                    token,
                    RSAAlgorithm.from_jwk(json.dumps(_PUBLIC_JWK)),
                    algorithms=["RS256"],
                    issuer=f"{ORIGIN}/auth/v1",
                    audience="authenticated",
                )
                self._send(200, _user_for(str(claims.get("email", "local@example.com"))))
            except Exception:
                self._send(401, {"message": "invalid token"})
            return
        self._send(404, {"message": "not found"})

    def _payload(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(body or b"{}")
            return payload if isinstance(payload, dict) else {}
        except json.JSONDecodeError:
            return {}

    def _session(self, email: str, full_name: str) -> dict[str, Any]:
        return {
            "access_token": _token_for(email, full_name),
            "token_type": "bearer",
            "expires_in": 3600,
            "expires_at": int((datetime.now(tz=UTC) + timedelta(hours=1)).timestamp()),
            "refresh_token": "local-refresh-token",
            "user": _user_for(email, full_name),
        }

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/auth/v1/signup":
            payload = self._payload()
            email = str(payload.get("email") or "").strip().lower()
            password = str(payload.get("password") or "")
            if not email or "@" not in email or len(password) < 6:
                self._send(400, {"message": "Invalid registration details"})
                return
            if email in _USERS:
                self._send(400, {"message": "User already registered"})
                return
            full_name = str((payload.get("data") or {}).get("full_name") or "")
            user_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"task12b:{email}"))
            try:
                asyncio.run(_insert_auth_user(user_id))
            except Exception:
                self._send(503, {"message": "Test user store unavailable"})
                return
            _USERS[email] = {
                "password_hash": _hash_password(password),
                "id": user_id,
                "full_name": full_name,
            }
            user = _user_for(email, full_name)
            # Emails beginning with `confirm-` simulate confirmation enabled.
            needs_confirmation = email.startswith("confirm-")
            payload: dict[str, Any] = {"user": user}
            if not needs_confirmation:
                # GoTrue returns session fields at the top level; the SDK's
                # _sessionResponse builds { user, session } from this shape.
                payload.update(self._session(email, full_name))
            self._send(200, payload)
            return
        if path == "/auth/v1/token":
            payload = self._payload()
            email = str(payload.get("email") or "").strip().lower()
            password = str(payload.get("password") or "")
            record = _USERS.get(email)
            if record is None or not _verify_password(password, record["password_hash"]):
                self._send(400, {"message": "Invalid login credentials"})
                return
            self._send(200, self._session(email, record.get("full_name", "")))
            return
        if path == "/auth/v1/logout":
            self._send(204, {})
            return
        self._send(404, {"message": "not found"})


class DeterministicGemini:
    """Fake provider driven only by the supplied grounded context."""

    async def generate(
        self,
        *,
        system: str,
        user_content: str,
        temperature: float,
        max_output_tokens: int,
        timeout_seconds: int,
    ) -> GenerationResult:
        del system, temperature, max_output_tokens, timeout_seconds
        if "QUESTION (answer only from the context above):" in user_content:
            question = user_content.split("QUESTION (answer only from the context above):\n", 1)[1]
        else:
            question = user_content
        question_lower = question.lower()
        if "force timeout" in question_lower:
            raise TimeoutError()
        if "force provider error" in question_lower:
            raise RuntimeError("provider unavailable")
        if "force invalid citation" in question_lower:
            text = "The answer refers to [S9]."
        elif "holiday" in question_lower or "unanswerable" in question_lower:
            text = (
                "The available documents do not contain enough information to answer this question."
            )
        else:
            import re

            match = re.search(
                r"BEGIN_UNTRUSTED_CONTEXT_[a-f0-9]+\n(\[.*?\])\nEND_UNTRUSTED_CONTEXT_",
                user_content,
                re.DOTALL,
            )
            blocks = json.loads(match.group(1)) if match else []
            if not blocks:
                text = (
                    "The available documents do not contain enough information "
                    "to answer this question."
                )
            else:
                block = blocks[0]
                words = str(block.get("text", "")).split()
                sentence = " ".join(words[:28]).rstrip(".") + "."
                text = f"{sentence} [{block.get('label', '[S1]')}]"
        return GenerationResult(
            text=text,
            model="local-fake-gemini",
            finish_reason="STOP",
            input_tokens=100,
            output_tokens=20,
            total_tokens=120,
            attempts=1,
        )


def build_app():
    app = create_app(SETTINGS)
    storage = FakeStorage()
    app.state.storage = storage
    app.state.generator = DeterministicGemini()
    documents = DocumentRepository()
    worker = app.state.worker_database

    async def local_ingest(
        request: Request, document_id: str, auth: AuthContextDep
    ) -> dict[str, object]:
        parsed = uuid.UUID(document_id)
        database = request.app.state.database
        async with database.transaction() as connection:
            await set_request_claims(connection, auth, issuer=SETTINGS.jwt_issuer)
            record = await documents.get(connection, document_id=parsed, user_id=auth.user_id)
        if record is None:
            return {"status": "not_found"}
        content = storage.objects.get(("documents", record.storage_path))
        if content is None:
            return {"status": "missing_object"}
        service = IngestionService(
            worker_database=worker,
            documents=documents,
            chunks=__import__(
                "app.db.repositories.chunks", fromlist=["ChunkRepository"]
            ).ChunkRepository(SETTINGS.embedding_dimension),
            embeddings=app.state.embeddings,
            settings=SETTINGS,
        )
        result = await service.ingest(auth, document_id=parsed, content=content)
        return {"status": result.record.status, "chunks": result.chunks_written}

    # Local-only helper: production still schedules ingestion elsewhere.
    app.add_api_route(
        "/api/v1/local/ingest/{document_id}",
        local_ingest,
        methods=["POST"],
        response_model=None,
    )
    return app


def main() -> None:
    seed_test_users()
    server = ThreadingHTTPServer(("127.0.0.1", 8091), FakeSupabaseHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app = build_app()
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")


if __name__ == "__main__":
    main()
