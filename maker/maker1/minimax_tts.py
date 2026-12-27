"""MiniMax Speech-2.8-HD TTS client with local SHA-256 content cache and edge-tts fallback."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import httpx
from pydantic_settings import BaseSettings, SettingsConfigDict


class MiniMaxTTSSettings(BaseSettings):
    """Loads MiniMax Speech API credentials automatically from process env or local .env file."""

    model_config = SettingsConfigDict(env_prefix="MINIMAX_", env_file=".env", extra="ignore")

    api_key: str = ""
    group_id: str = ""
    voice_id: str = "male-qn-jingying"
    tts_model: str = "speech-2.8-hd"
    base_url: str = "https://api.minimax.chat"


def _sha256_key(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


class MiniMaxTTSClient:
    """Synthesizes natural Chinese/English voiceover via MiniMax Speech API, with local cache & edge-tts fallback.

    Environment variables (auto-loaded from `.env` if present):
    - ``MINIMAX_API_KEY``: MiniMax API bearer token (if unset and ``allow_edge_fallback=True``, falls back to ``edge-tts``)
    - ``MINIMAX_GROUP_ID``: optional MiniMax GroupId query parameter
    - ``MINIMAX_VOICE_ID``: default voice ID (e.g. cloned or designed channel voice)
    - ``MINIMAX_TTS_MODEL``: default ``"speech-2.8-hd"``
    - ``MINIMAX_BASE_URL``: default ``"https://api.minimax.chat"``
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        group_id: str | None = None,
        voice_id: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        cache_dir: Path | None = None,
        allow_edge_fallback: bool = False,
        timeout_sec: float = 45.0,
    ) -> None:
        env_cfg = MiniMaxTTSSettings()
        self.api_key = (api_key if api_key is not None else env_cfg.api_key).strip()
        self.group_id = (group_id if group_id is not None else env_cfg.group_id).strip()
        self.voice_id = (voice_id or env_cfg.voice_id).strip()
        self.model = (model or env_cfg.tts_model).strip()
        self.base_url = (base_url or env_cfg.base_url).rstrip("/")
        self.cache_dir = cache_dir or (Path.home() / ".cache" / "maker1" / "tts")
        self.allow_edge_fallback = allow_edge_fallback
        self.timeout_sec = timeout_sec

    def _convert_to_wav(self, src_path: Path, dst_wav: Path, *, trim_silence: bool = True) -> Path:
        dst_wav.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["ffmpeg", "-y", "-nostdin", "-v", "error", "-i", str(src_path)]
        if trim_silence:
            cmd.extend([
                "-af",
                "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB,"
                "areverse,silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,areverse",
            ])
        cmd.extend(["-ar", "48000", "-ac", "2", str(dst_wav)])
        subprocess.run(cmd, check=True)
        return dst_wav

    def synthesize(
        self,
        text: str,
        output_wav: Path,
        *,
        voice_id: str | None = None,
        speed: float = 1.04,
        emotion: str | None = None,
        trim_silence: bool = True,
        cache_context: str = "",
    ) -> dict[str, Any]:
        """Synthesize a single line to 48kHz stereo WAV with deterministic local cache reuse."""
        chosen_voice = voice_id or self.voice_id
        if not self.api_key and not self.allow_edge_fallback:
            raise RuntimeError("MINIMAX_API_KEY is not set and edge-tts fallback is disabled.")
        backend = "minimax" if self.api_key else "edge_tts"
        cache_id = _sha256_key(f"{backend}|{self.model}|{chosen_voice}|{speed:.3f}|{emotion or ''}|{trim_silence}|{text}")
        if cache_context:
            cache_id = _sha256_key(f"{cache_id}|{cache_context}")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cached_wav = self.cache_dir / f"{cache_id}.wav"

        output_wav = Path(output_wav)
        output_wav.parent.mkdir(parents=True, exist_ok=True)

        if cached_wav.exists() and cached_wav.stat().st_size > 100:
            shutil.copy2(cached_wav, output_wav)
            return {"path": str(output_wav), "backend": backend, "cache_hit": True, "voice_id": chosen_voice}

        raw_mp3 = self.cache_dir / f"{cache_id}.mp3"
        if backend == "minimax":
            url = f"{self.base_url}/v1/t2a_v2"
            if self.group_id:
                url = f"{url}?GroupId={self.group_id}"
            voice_setting: dict[str, Any] = {
                "voice_id": chosen_voice,
                "speed": speed,
                "vol": 1.0,
                "pitch": 0,
            }
            if emotion:
                voice_setting["emotion"] = emotion
            payload = {
                "model": self.model,
                "text": text,
                "stream": False,
                "voice_setting": voice_setting,
                "audio_setting": {
                    "sample_rate": 32000,
                    "bitrate": 128000,
                    "format": "mp3",
                    "channel": 1,
                },
            }
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            with httpx.Client(timeout=self.timeout_sec) as client:
                resp = client.post(url, json=payload, headers=headers)
                resp.raise_for_status()
                body = resp.json()
            audio_hex = (body.get("data") or {}).get("audio")
            if not audio_hex:
                base_resp = body.get("base_resp") or {}
                raise RuntimeError(
                    f"MiniMax TTS failed: status_code={base_resp.get('status_code')} "
                    f"msg={base_resp.get('status_msg')}"
                )
            raw_mp3.write_bytes(bytes.fromhex(audio_hex))
        else:
            edge_bin = shutil.which("edge-tts") or "/opt/anaconda3/bin/edge-tts"
            if not Path(edge_bin).exists() and not shutil.which(edge_bin):
                raise RuntimeError("Neither MINIMAX_API_KEY nor edge-tts binary is available.")
            edge_voice = "zh-CN-YunxiNeural"
            rate_pct = int(round((speed - 1.0) * 100))
            rate_str = f"{rate_pct:+d}%"
            fixed_text = re.sub(r"\s+", " ", re.sub(r"AI", " A I ", text)).strip()
            subprocess.run(
                [edge_bin, "--voice", edge_voice, f"--rate={rate_str}", "--text", fixed_text, "--write-media", str(raw_mp3)],
                check=True,
                capture_output=True,
                timeout=self.timeout_sec,
            )

        self._convert_to_wav(raw_mp3, cached_wav, trim_silence=trim_silence)
        raw_mp3.unlink(missing_ok=True)
        shutil.copy2(cached_wav, output_wav)
        return {"path": str(output_wav), "backend": backend, "cache_hit": False, "voice_id": chosen_voice}
