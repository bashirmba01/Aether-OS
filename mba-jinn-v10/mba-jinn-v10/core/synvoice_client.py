"""
SynVoice Client for Autonomous AI Copilot
Integrates with https://synvoice.io API (ElevenLabs & Ultra HD Voice Generation)
Supports:
- 46,000+ Voices (Signature, Studio HD, Cloned, Multilingual, Urdu/Hindi/English)
- Automatic queue polling & signed download
- Local audio disk caching for instant low-latency replay (0 credits spent on repeated phrases)
- Fallback resilience
"""

import os
import json
import time
import hashlib
import urllib.request
import urllib.parse
from pathlib import Path
from typing import Optional, Dict, Any, List

# Default API Configuration (must come from environment or key store, never hardcoded)
DEFAULT_TOKEN = os.environ.get("SYNVOICE_API_KEY", "").strip()
BASE_URL = "https://synvoice.io"
CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "synvoice_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Curated high-fidelity voices for Autonomous Copilot characters
PRESET_VOICES = {
    "jarvis": {
        "id": 52828,
        "name": "Aaron - well spoken british",
        "gender": "male",
        "lang": "en-GB",
        "model": "Signature",
        "desc": "Composed British butler with impeccable diction and crisp tone."
    },
    "jarvis_alt": {
        "id": 52833,
        "name": "Kelvin - Calm Young British Male",
        "gender": "male",
        "lang": "en-GB",
        "model": "Signature",
        "desc": "Calm, tech-savvy British male voice."
    },
    "soulmate": {
        "id": 52813,
        "name": "Johanna - Calm, Friendly and Inviting",
        "gender": "female",
        "lang": "en-US",
        "model": "Signature",
        "desc": "Warm, emotionally expressive, friendly and supportive companion voice."
    },
    "munshi": {
        "id": 111023,
        "name": "Amjid - Urdu Documentary Narrator",
        "gender": "male",
        "lang": "ur-PK",
        "model": "Signature",
        "desc": "Deep, authoritative, natural Pakistani Urdu documentary narrator."
    },
    "urdu_companion": {
        "id": 111023,
        "name": "Amjid - Urdu Narrator",
        "gender": "male",
        "lang": "ur-PK",
        "model": "Signature",
        "desc": "Fluent natural Urdu with authentic Pakistani cadence."
    },
    "pashto_clone": {
        "id": 109983,
        "name": "pashto",
        "gender": "male",
        "lang": "ur-PK",
        "model": "Clone-Voice",
        "desc": "Personal custom cloned voice profile."
    },
    "rachel_hd": {
        "id": 17,
        "name": "Rachel - Original",
        "gender": "female",
        "lang": "en-US",
        "model": "Studio HD",
        "desc": "Crystal-clear corporate executive voice."
    }
}


class SynVoiceClient:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or DEFAULT_TOKEN
        self._headers = {
            "Authorization": f"Bearer {self.api_key}",
            "xi-api-key": self.api_key,
            "Content-Type": "application/json",
            "User-Agent": "Autonomous-Copilot-SynVoice/1.0"
        }

    def _get_cache_path(self, voice_id: int, text: str) -> Path:
        """Create MD5 hash cache key to store audio files locally."""
        key = f"{voice_id}_{text.strip()}"
        h = hashlib.md5(key.encode("utf-8")).hexdigest()
        return CACHE_DIR / f"syn_{voice_id}_{h}.mp3"

    def get_user_info(self) -> Dict[str, Any]:
        """Fetch user profile, subscription plan, and credit balance."""
        url = f"{BASE_URL}/v1/user"
        req = urllib.request.Request(url, headers=self._headers)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data
        except Exception as e:
            return {"status": "error", "message": str(e)}

    def list_voices(self, search: Optional[str] = None, model: Optional[str] = "Signature",
                    gender: Optional[str] = None, language: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Search and list voices from SynVoice catalog (46,000+ voices)."""
        params = {}
        if search:
            params["search"] = search
        if model:
            params["model"] = model
        if gender:
            params["gender"] = gender
        if language:
            params["language"] = language

        qs = urllib.parse.urlencode(params)
        url = f"{BASE_URL}/v1/voices?{qs}" if qs else f"{BASE_URL}/v1/voices"

        req = urllib.request.Request(url, headers=self._headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                voices = data.get("voices", [])
                return voices[:limit]
        except Exception as e:
            print(f"[SynVoice] list_voices error: {e}")
            return []

    def synthesize(self, text: str, voice_id: Optional[int] = None, character: Optional[str] = None,
                   timeout_sec: int = 25) -> Dict[str, Any]:
        """
        Generate high-fidelity neural speech for text.
        1. Checks local cache for instant 0ms playback
        2. Posts generation request to /v1/text-to-speech/{voice_id}
        3. Polls status queue until completed
        4. Downloads audio and caches on disk
        """
        text = text.strip()
        if not text:
            return {"status": "error", "error": "Empty text"}

        # Resolve voice ID
        target_voice_id = 52828 # Default Jarvis / Aaron
        target_voice_name = "Aaron - well spoken british"

        if character and character.lower() in PRESET_VOICES:
            p = PRESET_VOICES[character.lower()]
            target_voice_id = p["id"]
            target_voice_name = p["name"]
        elif voice_id:
            target_voice_id = int(voice_id)
            target_voice_name = f"Voice #{target_voice_id}"

        # 1. Check local disk cache
        cache_file = self._get_cache_path(target_voice_id, text)
        if cache_file.exists() and cache_file.stat().st_size > 500:
            audio_bytes = cache_file.read_bytes()
            return {
                "status": "ok",
                "cached": True,
                "voice_id": target_voice_id,
                "voice_name": target_voice_name,
                "audio_bytes": audio_bytes,
                "format": "audio/mp3",
                "length": len(audio_bytes)
            }

        # 2. Queue synthesis on SynVoice
        url = f"{BASE_URL}/v1/text-to-speech/{target_voice_id}"
        payload = json.dumps({"text": text}).encode("utf-8")
        req = urllib.request.Request(url, data=payload, headers=self._headers, method="POST")

        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                res_data = json.loads(resp.read().decode("utf-8"))

            status_url = res_data.get("status_url")
            queue_uuid = res_data.get("queue_uuid")
            if not status_url:
                return {"status": "error", "error": "No queue status URL returned", "details": res_data}

            # 3. Poll queue until completed
            start_t = time.time()
            download_url = None
            while time.time() - start_t < timeout_sec:
                time.sleep(1.5)
                qreq = urllib.request.Request(status_url, headers=self._headers)
                try:
                    with urllib.request.urlopen(qreq, timeout=6) as qresp:
                        qdata = json.loads(qresp.read().decode("utf-8"))
                        status = qdata.get("data", {}).get("status")
                        if status == "completed":
                            download_url = qdata.get("data", {}).get("download_url")
                            break
                        elif status == "failed":
                            err_msg = qdata.get("data", {}).get("error_message") or "Synthesis failed on server"
                            return {"status": "error", "error": err_msg, "queue_uuid": queue_uuid}
                except Exception as ex:
                    pass

            if not download_url:
                return {"status": "error", "error": "Queue synthesis timed out"}

            # 4. Download and cache audio
            with urllib.request.urlopen(download_url, timeout=10) as dresp:
                audio_bytes = dresp.read()

            if len(audio_bytes) > 200:
                try:
                    cache_file.write_bytes(audio_bytes)
                except Exception:
                    pass

            return {
                "status": "ok",
                "cached": False,
                "voice_id": target_voice_id,
                "voice_name": target_voice_name,
                "audio_bytes": audio_bytes,
                "format": "audio/mp3",
                "length": len(audio_bytes),
                "download_url": download_url
            }

        except urllib.error.HTTPError as he:
            err_body = he.read().decode("utf-8", errors="ignore")
            return {"status": "error", "error": f"HTTP {he.code}: {err_body}"}
        except Exception as e:
            return {"status": "error", "error": str(e)}


# Global instance
synvoice = SynVoiceClient()
