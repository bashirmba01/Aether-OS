# MBA JINN — License Test Kit (Guide)

Ye kit tumhare **apne license system** ko test karne ke liye hai.

## Files

| File | Kaam |
|---|---|
| `private.pem` | **TUMHARI MASTER KEY** — is se licenses sign hote hain. **Kisi ko mat do, kahin upload mat karo.** Ye kho jaye ya leak ho jaye to `node gen-keys.js --force` se nayi banao (purane licenses invalid ho jayenge). |
| `public.pem` | Public key — ye MBA JINN me lagti hai taake wo licenses verify kar sake. |
| `mint-test-license.py` | 1 saal ka TEST license banata hai (is PC ke HWID par bound) aur install karta hai. |
| `test-license.txt` | Script chalane ke baad banegi — tumhara test license token. |

## Test — Step by Step (apne Windows PC par)

**1.** `mba-jinn-v10.zip` extract karo, phir is kit ki **4 files** usi folder me copy karo
(jahan `main.py` aur `core` folder hai).

**2.** Ek dafa:
```
pip install cryptography
```

**3.** `config.yaml` kholo, `license:` section me public key lagao:
```yaml
license:
  server_url: "http://localhost:8761"
  public_key: |
    -----BEGIN PUBLIC KEY-----
    (yahan public.pem ka poora content paste karo)
    -----END PUBLIC KEY-----
  cache_file: "~/.stonic/license.json"
  required: false
```
(`REPLACE_WITH_YOUR_PUBLIC_KEY` wali line hata kar ye block lagao —
`|` ke baad wali lines ke aage 4 spaces zaroori hain.)

**4.** License banao + install karo:
```
python mint-test-license.py
```
Agar `✅ LICENSE VALID` aya — license install ho gaya.

> **Imandari se note:** ye test license server ke baghair banaya gaya hai, is liye
> MBA JINN isay **7 din ki offline grace** me "valid" dikhayega (status: `grace`,
> plan: pro, full features). Crypto signature, HWID binding aur expiry — teenon
> asal ki tarah test honge. Asal customers ka flow neeche "Asal flow" me hai
> (server se activation).

**5.** MBA JINN chalao:
```
python main.py --text
```
`sarkaar, license check karo` likho — jawab aana chahiye: **grace/valid, plan pro**.

## Kya test kar sakte ho

- **Valid license** — full features (step 5).
- **Expiry** — `mint-test-license.py` me `365` ki jaga `1` din karke dobara chalao, kal check karo (ya system date aage karke — apne risk par).
- **HWID binding** — `test-license.txt` ko doosre PC par le jao: wahan `HWID_MISMATCH` ana chahiye (yehi proof hai ke license copy nahi ho sakta).
- **Tamper** — token ka ek character badlo: `BAD_SIGNATURE` ana chahiye.

## Asal flow (customers ke liye, baad me)

1. VPS par `license-server` chalao (guide: `Stonic-License-VPS-Cloudflare-Deployment-Guide.md`) —
   `keys/` folder me **yehi** `private.pem` rakho.
2. Admin panel (mobile se bhi) kholo → customer ka license issue karo → license key milegi.
3. Customer `python main.py` me activate karega — uske HWID par bound token ban jayega.
4. Non-paying customer → panel se **suspend** (data delete nahi hota — tumhara usool).

## Zaroori

- `private.pem` = tumhare pure license system ki jad. Is ka backup ek mehfooz jaga (USB) par rakho.
- Ye test license sirf **is PC** par chalega (HWID locked).
