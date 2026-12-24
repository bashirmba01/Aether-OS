# MBA JINN skill — pdf_toolkit
"""Extract text, count pages, and inspect PDF files without online APIs."""

import os
import re

SKILL_META = {
    "name": "pdf_toolkit",
    "description": (
        "Inspect, count pages, and extract readable text from PDF documents. "
        "Misal: 'is PDF ko parho', 'PDF me se text nikalo'. "
        "Args: path (absolute path to PDF file), max_pages (default 5)."
    ),
    "args": {
        "path": "Path to the .pdf file on PC.",
        "max_pages": "Optional max pages to extract (default 5)."
    }
}

def _run(args=None):
    args = args or {}
    pdf_path = (args.get("path") or "").strip().strip('"').strip("'")
    
    if not pdf_path:
        return "PDF file ka path batayein (e.g. 'C:\\Users\\...\\document.pdf')."
        
    if not os.path.exists(pdf_path):
        return f"File nahi mili: {pdf_path}"
        
    try:
        max_pages = int(args.get("max_pages") or 5)
    except Exception:
        max_pages = 5

    # Strategy 1: pypdf / PyPDF2 / pdfplumber if installed
    for lib in ("pypdf", "PyPDF2"):
        try:
            mod = __import__(lib)
            reader = mod.PdfReader(pdf_path)
            num_pages = len(reader.pages)
            extracted = []
            for i in range(min(num_pages, max_pages)):
                page = reader.pages[i]
                txt = page.extract_text() or ""
                if txt.strip():
                    extracted.append(f"--- [Page {i+1}] ---\n{txt.strip()}")
            content = "\n\n".join(extracted)
            return (
                f"📄 [PDF Document Reader ({lib})]:\n"
                f"• Total Pages: {num_pages} (Extracted first {min(num_pages, max_pages)} pages)\n\n"
                f"{content[:3500]}"
            )
        except Exception:
            continue

    # Strategy 2: Fast regex stream extraction fallback (pure python, no deps)
    try:
        with open(pdf_path, "rb") as f:
            raw = f.read()
        
        # Count /Type /Page
        page_matches = re.findall(rb"/Type\s*/Page\b", raw)
        num_pages = len(page_matches) or 1
        
        # Find stream blocks
        text_chunks = []
        for match in re.finditer(rb"stream[\r\n]+(.*?)[\r\n]+endstream", raw, re.DOTALL):
            chunk = match.group(1)
            # Try plain ASCII strings inside parentheses (BT ... ET)
            strings = re.findall(rb"\((.*?)\)", chunk)
            for s in strings:
                try:
                    dec = s.decode("latin1", errors="ignore").strip()
                    if len(dec) > 3 and not dec.startswith("/"):
                        text_chunks.append(dec)
                except Exception:
                    pass
            if len(text_chunks) >= 80:
                break
                
        preview = " ".join(text_chunks)[:1500] if text_chunks else "Text format compressed or scanned image."
        return (
            f"📄 [PDF Inspection (Native Stream Scanner)]:\n"
            f"• Estimated Pages: ~{num_pages}\n"
            f"• File Size: {round(len(raw) / 1024, 1)} KB\n"
            f"• Extracted Text Preview:\n{preview}\n\n"
            f"(Install 'pypdf' for full deep textual formatting: pip install pypdf)"
        )
    except Exception as e:
        return f"PDF parse karne mein error: {e}"

def register():
    return {
        "name": SKILL_META["name"],
        "description": SKILL_META["description"],
        "args": SKILL_META["args"],
        "run": _run
    }


# Phase 2: agency-agents frontmatter (see skills/<name>.md for the full brief).
SKILL_FRONTMATTER = {
    'name': 'pdf_toolkit',
    'description': "Inspect, count pages, and extract readable text from PDF documents. Misal: 'is PDF ko parho', 'PDF me se text nikalo'. Args: path (absolute path to...",
    'color': '#6366F1',
    'emoji': '🎛️',
    'vibe': 'helpful, direct, plain-English',
    "services": ['path', 'max_pages'],
}
