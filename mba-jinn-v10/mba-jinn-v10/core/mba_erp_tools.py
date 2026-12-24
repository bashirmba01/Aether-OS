# MBA JINN — (c) 2026 Bashir — MIT License.
"""Direct MBA SoftHub SaaS & ERP integration tools for School, Pharmigo, Restaurant, Shopigo & Admin.

Lets the AI assistant read summaries, search records, and safely create/update entries
across the user's cloud SaaS portals with explicit confirmation before mutating data.
"""
from __future__ import annotations

from datetime import datetime
import json
import os
from typing import Any
import uuid

DEFAULT_API_BASE = "https://api.mbasofthub.com"

_DEFAULT_TENANTS = {
    "school": "school.mbasofthub.com",
    "pharmigo": "pharmigo.mbasofthub.com",
    "restaurant": "restaurant.mbasofthub.com",
    "shopigo": "default_shop",
}

_VALID_PRODUCTS = {"school", "pharmigo", "restaurant", "shopigo", "saas_status", "admin"}


def _get_erp_config(config: dict[str, Any] | None = None) -> dict[str, str]:
    erp = ((config or {}).get("erp") or {}) if isinstance(config, dict) else {}
    api_base = str(
        os.environ.get("MBA_ERP_API_BASE")
        or erp.get("api_base")
        or DEFAULT_API_BASE
    ).strip().rstrip("/")
    tenant_override = str(
        os.environ.get("MBA_ERP_TENANT_DOMAIN")
        or erp.get("tenant_domain")
        or ""
    ).strip().lower()
    admin_secret = str(
        os.environ.get("MBA_ADMIN_SECRET")
        or erp.get("admin_secret")
        or ""
    ).strip()
    return {
        "api_base": api_base or DEFAULT_API_BASE,
        "tenant_domain": tenant_override,
        "admin_secret": admin_secret,
    }


def _resolve_tenant(product: str, explicit_tenant: str | None, cfg_erp: dict[str, str]) -> str:
    raw = str(explicit_tenant or "").strip().lower()
    if raw:
        return raw
    if cfg_erp.get("tenant_domain"):
        # Use configured tenant only when product matches or user set a specific portal domain.
        td = cfg_erp["tenant_domain"]
        if product in ("school", "pharmigo", "restaurant", "shopigo"):
            return td
    return _DEFAULT_TENANTS.get(product, "school.mbasofthub.com")


def _http_json(
    method: str,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout_s: float = 10.0,
) -> tuple[int, dict[str, Any]]:
    import requests

    req_headers = {"User-Agent": "MBA-JINN-ERP/1.0", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    resp = requests.request(
        method.upper(),
        url,
        params=params,
        json=payload,
        headers=req_headers,
        timeout=timeout_s,
    )
    try:
        body = resp.json() if resp.text else {}
    except Exception:
        body = {"raw": (resp.text or "")[:500]}
    if not isinstance(body, dict):
        body = {"data": body}
    return int(resp.status_code), body


def _school_tables_from_sync(body: dict[str, Any]) -> dict[str, Any]:
    tables: dict[str, Any] = {}
    if isinstance(body.get("data"), dict):
        tables.update(body["data"])
    for k in ("students", "teachers", "classes", "fees", "settings"):
        if k not in tables and k in body and body[k] is not None:
            tables[k] = body[k]
    return tables


def _count_rows(val: Any) -> int:
    if isinstance(val, list):
        return len(val)
    if isinstance(val, dict):
        return len(val)
    return 0


def erp_get_summary(
    product: str = "school",
    *,
    tenant: str | None = None,
    config: dict[str, Any] | None = None,
    http_fn=_http_json,
) -> dict[str, Any]:
    """Fetch live cloud summary from MBA SoftHub SaaS APIs."""
    prod = str(product or "school").strip().lower()
    if prod not in _VALID_PRODUCTS:
        return {
            "ok": False,
            "result": f"Unsupported product '{prod}'. Choose from: {', '.join(sorted(_VALID_PRODUCTS))}.",
            "needs_confirmation": False,
        }

    cfg_erp = _get_erp_config(config)
    api_base = cfg_erp["api_base"]
    ten = _resolve_tenant(prod, tenant, cfg_erp)

    try:
        if prod == "school":
            code, body = http_fn("GET", f"{api_base}/api/school/sync", params={"tenant_id": ten})
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"School sync failed (HTTP {code}): {body.get('error', body)}", "needs_confirmation": False}
            tables = _school_tables_from_sync(body)
            counts = {k: _count_rows(v) for k, v in tables.items() if isinstance(v, (list, dict))}
            summary_parts = [f"{k}: {c}" for k, c in sorted(counts.items())] or ["No synced tables yet"]
            return {
                "ok": True,
                "product": "school",
                "tenant": body.get("tenantId") or ten,
                "counts": counts,
                "result": f"School Portal ({ten}) live summary — " + ", ".join(summary_parts),
                "needs_confirmation": False,
            }

        if prod == "pharmigo":
            code, body = http_fn("GET", f"{api_base}/api/db/sync", params={"tenant": ten})
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"Pharmigo sync failed (HTTP {code}): {body.get('error', body)}", "needs_confirmation": False}
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            counts = {k: _count_rows(v) for k, v in data.items() if isinstance(v, (list, dict))}
            summary_parts = [f"{k}: {c}" for k, c in sorted(counts.items())] or ["No synced tables yet"]
            return {
                "ok": True,
                "product": "pharmigo",
                "tenant": body.get("tenant") or ten,
                "counts": counts,
                "result": f"Pharmigo Portal ({ten}) live summary — " + ", ".join(summary_parts),
                "needs_confirmation": False,
            }

        if prod == "restaurant":
            code, body = http_fn("GET", f"{api_base}/api/restaurant/sync", params={"tenant_id": ten})
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"Restaurant sync failed (HTTP {code}): {body.get('error', body)}", "needs_confirmation": False}
            orders = body.get("orders") or []
            menu = body.get("menu") or []
            tables = body.get("tables") or []
            revenue = round(sum(float(o.get("totalAmount") or 0) for o in orders if isinstance(o, dict)), 2)
            counts = {"orders": len(orders), "menu_items": len(menu), "tables": len(tables), "orders_total_amount": revenue}
            return {
                "ok": True,
                "product": "restaurant",
                "tenant": body.get("tenantId") or ten,
                "counts": counts,
                "result": f"Restaurant Portal ({ten}) — Orders: {len(orders)} (Total: {revenue}), Menu items: {len(menu)}, Tables: {len(tables)}",
                "needs_confirmation": False,
            }

        if prod == "shopigo":
            code, body = http_fn("GET", f"{api_base}/api/shopigo/sync", params={"tenant_id": ten})
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"Shopigo sync failed (HTTP {code}): {body.get('error', body)}", "needs_confirmation": False}
            products = body.get("products") or []
            customers = body.get("customers") or []
            sales = body.get("sales") or []
            counts = {"products": len(products), "customers": len(customers), "sales": len(sales)}
            return {
                "ok": True,
                "product": "shopigo",
                "tenant": body.get("tenantId") or ten,
                "counts": counts,
                "result": f"Shopigo Portal ({ten}) — Products: {len(products)}, Customers: {len(customers)}, Sales: {len(sales)}",
                "needs_confirmation": False,
            }

        if prod == "saas_status":
            sub_prod = "school" if "school" in ten else ("pharmigo" if "pharmigo" in ten else ("restaurant" if "restaurant" in ten else "shopigo"))
            code, body = http_fn("GET", f"{api_base}/api/saas/status", params={"domain": ten, "product": sub_prod})
            if code != 200:
                return {"ok": False, "result": f"SaaS status check failed (HTTP {code}): {body.get('error', body)}", "needs_confirmation": False}
            return {
                "ok": True,
                "product": "saas_status",
                "tenant": ten,
                "status_data": body,
                "result": (
                    f"SaaS Status for {ten}: status={body.get('status')}, active={body.get('active')}, "
                    f"plan={body.get('plan')}, expires={body.get('expires_at') or body.get('expiry_date') or 'N/A'}"
                ),
                "needs_confirmation": False,
            }

        # prod == "admin"
        return erp_admin_analytics(config=config, http_fn=http_fn)
    except Exception as exc:
        return {"ok": False, "result": f"ERP summary error for {prod}: {exc}", "needs_confirmation": False}


def erp_admin_analytics(
    *,
    product_filter: str = "",
    status_filter: str = "",
    config: dict[str, Any] | None = None,
    http_fn=_http_json,
) -> dict[str, Any]:
    """Fetch live Master Admin Command Center analytics from `/api/saas/domains` and `/api/licenses`."""
    cfg_erp = _get_erp_config(config)
    api_base = cfg_erp["api_base"]
    secret = cfg_erp.get("admin_secret") or ""
    if not secret:
        return {
            "ok": False,
            "result": (
                "MBA Admin Secret is not configured. Ask the user to add 'ERP Admin Secret' "
                "under Settings -> AI Engine & API Keys (or set MBA_ADMIN_SECRET)."
            ),
            "needs_confirmation": False,
        }

    try:
        hdrs = {"x-admin-secret": secret}
        d_code, d_body = http_fn("GET", f"{api_base}/api/saas/domains", headers=hdrs)
        if d_code != 200 or not d_body.get("ok"):
            return {
                "ok": False,
                "result": f"Admin domains analytics failed (HTTP {d_code}): {d_body.get('error', d_body)}",
                "needs_confirmation": False,
            }

        l_code, l_body = http_fn("GET", f"{api_base}/api/licenses", headers=hdrs)
        licenses = l_body.get("licenses") if (l_code == 200 and isinstance(l_body.get("licenses"), list)) else []
        all_domains = d_body.get("domains") if isinstance(d_body.get("domains"), list) else []

        p_filt = str(product_filter or "").strip().upper()
        s_filt = str(status_filter or "").strip().lower()
        filtered = []
        for dom in all_domains:
            if not isinstance(dom, dict):
                continue
            pc = str(dom.get("productCode") or "").upper()
            st = str(dom.get("status") or ("active" if dom.get("active") else "expired")).lower()
            if p_filt and p_filt != pc:
                continue
            if s_filt and s_filt not in st:
                continue
            filtered.append(dom)

        by_product: dict[str, int] = {}
        active_paid = 0
        active_trial = 0
        expired_cnt = 0
        expiring_soon: list[dict[str, Any]] = []

        for dom in filtered:
            pc = str(dom.get("productCode") or "OTHER").upper()
            by_product[pc] = by_product.get(pc, 0) + 1
            st = str(dom.get("status") or "").lower()
            plan = str(dom.get("planTier") or dom.get("plan") or "").lower()
            is_act = bool(dom.get("active")) or st in ("active", "trial")
            if is_act and ("trial" in st or "trial" in plan):
                active_trial += 1
            elif is_act:
                active_paid += 1
            else:
                expired_cnt += 1
            dr = dom.get("daysRemaining")
            if isinstance(dr, (int, float)) and 0 <= dr <= 7:
                expiring_soon.append({
                    "domain": dom.get("domain"),
                    "clientName": dom.get("clientName"),
                    "productCode": pc,
                    "daysRemaining": dr,
                })

        lic_active = sum(1 for lc in licenses if isinstance(lc, dict) and str(lc.get("status") or "").lower() in ("active", "activated"))
        lic_unused = sum(1 for lc in licenses if isinstance(lc, dict) and str(lc.get("status") or "").lower() in ("unused", "pending", "issued"))
        analytics = {
            "total_domains": len(filtered),
            "active_paid": active_paid,
            "active_trial": active_trial,
            "expired_or_suspended": expired_cnt,
            "by_product": by_product,
            "expiring_soon": expiring_soon[:10],
            "licenses": {
                "total": len(licenses),
                "active": lic_active,
                "unused": lic_unused,
            },
        }
        prod_str = ", ".join(f"{k}:{v}" for k, v in sorted(by_product.items())) or "none"
        exp_str = (
            "; expiring <=7d: " + ", ".join(f"{e['domain']} ({e['daysRemaining']}d)" for e in expiring_soon[:5])
            if expiring_soon else ""
        )
        summary = (
            f"MBA SoftHub Admin Analytics — SaaS Portals: {len(filtered)} "
            f"(Paid Active: {active_paid}, Trial: {active_trial}, Expired: {expired_cnt}) | "
            f"Products: [{prod_str}] | Desktop/SaaS Licenses: {len(licenses)} total ({lic_active} active, {lic_unused} unused){exp_str}"
        )
        return {
            "ok": True,
            "product": "admin",
            "analytics": analytics,
            "domains_sample": filtered[:15],
            "result": summary,
            "needs_confirmation": False,
        }
    except Exception as exc:
        return {"ok": False, "result": f"Admin analytics error: {exc}", "needs_confirmation": False}


def erp_search_records(
    product: str,
    query: str,
    *,
    record_type: str | None = None,
    tenant: str | None = None,
    limit: int = 10,
    config: dict[str, Any] | None = None,
    http_fn=_http_json,
) -> dict[str, Any]:
    """Search synced records in School, Pharmigo, Restaurant, or Shopigo by keyword."""
    prod = str(product or "").strip().lower()
    q = str(query or "").strip().lower()
    if prod not in {"school", "pharmigo", "restaurant", "shopigo"}:
        return {"ok": False, "result": "product must be one of: school, pharmigo, restaurant, shopigo.", "needs_confirmation": False}
    if not q:
        return {"ok": False, "result": "Missing search query.", "needs_confirmation": False}

    cfg_erp = _get_erp_config(config)
    api_base = cfg_erp["api_base"]
    ten = _resolve_tenant(prod, tenant, cfg_erp)
    lim = max(1, min(int(limit or 10), 25))
    rtype = str(record_type or "").strip().lower()

    try:
        collections: dict[str, list[Any]] = {}
        if prod == "school":
            code, body = http_fn("GET", f"{api_base}/api/school/sync", params={"tenant_id": ten})
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"School sync failed (HTTP {code})", "needs_confirmation": False}
            for k, v in _school_tables_from_sync(body).items():
                if isinstance(v, list):
                    collections[k] = v
        elif prod == "pharmigo":
            code, body = http_fn("GET", f"{api_base}/api/db/sync", params={"tenant": ten})
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"Pharmigo sync failed (HTTP {code})", "needs_confirmation": False}
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            for k, v in data.items():
                if isinstance(v, list):
                    collections[k] = v
        elif prod == "restaurant":
            code, body = http_fn("GET", f"{api_base}/api/restaurant/sync", params={"tenant_id": ten})
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"Restaurant sync failed (HTTP {code})", "needs_confirmation": False}
            for k in ("orders", "menu", "tables"):
                if isinstance(body.get(k), list):
                    collections[k] = body[k]
        else:  # shopigo
            code, body = http_fn("GET", f"{api_base}/api/shopigo/sync", params={"tenant_id": ten})
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"Shopigo sync failed (HTTP {code})", "needs_confirmation": False}
            for k in ("products", "customers", "sales"):
                if isinstance(body.get(k), list):
                    collections[k] = body[k]

        matches: list[dict[str, Any]] = []
        for col_name, rows in collections.items():
            if rtype and rtype not in col_name.lower():
                continue
            for row in rows:
                blob = json.dumps(row, ensure_ascii=False, default=str).lower()
                if q in blob:
                    matches.append({"table": col_name, "record": row})
                    if len(matches) >= lim:
                        break
            if len(matches) >= lim:
                break

        if not matches:
            return {
                "ok": True,
                "product": prod,
                "tenant": ten,
                "matches": [],
                "result": f"No '{query}' matches found in {prod} ({ten}).",
                "needs_confirmation": False,
            }

        lines = [f"Found {len(matches)} match(es) in {prod} ({ten}) for '{query}':"]
        for i, m in enumerate(matches, 1):
            rec_str = json.dumps(m["record"], ensure_ascii=False, default=str)[:240]
            lines.append(f"{i}. [{m['table']}] {rec_str}")
        return {
            "ok": True,
            "product": prod,
            "tenant": ten,
            "matches": matches,
            "result": "\n".join(lines),
            "needs_confirmation": False,
        }
    except Exception as exc:
        return {"ok": False, "result": f"ERP search error: {exc}", "needs_confirmation": False}


def _match_record(existing: Any, criteria_or_rec: dict[str, Any]) -> bool:
    if not isinstance(existing, dict):
        return False
    for key in ("id", "rollNumber", "roll_number", "barcode", "orderNumber", "sku", "email", "phone", "name"):
        target_val = criteria_or_rec.get(key)
        if target_val is not None and str(target_val).strip():
            ex_val = existing.get(key)
            if ex_val is not None and str(ex_val).strip().lower() == str(target_val).strip().lower():
                return True
    return False


def erp_create_or_update_entry(
    product: str,
    table: str,
    record: dict[str, Any],
    *,
    mode: str = "upsert",
    match_by: dict[str, Any] | None = None,
    tenant: str | None = None,
    confirm: bool = False,
    config: dict[str, Any] | None = None,
    http_fn=_http_json,
) -> dict[str, Any]:
    """Create or update a record in School/Pharmigo synced store with explicit confirmation."""
    prod = str(product or "").strip().lower()
    tbl = str(table or "").strip()
    op = str(mode or "upsert").strip().lower()
    if prod not in {"school", "pharmigo", "restaurant"}:
        return {
            "ok": False,
            "result": "Direct entry write currently supports: school, pharmigo, or restaurant (orders).",
            "needs_confirmation": False,
        }
    if not tbl:
        return {"ok": False, "result": "Target table name is required (e.g. 'students', 'fees', 'pharmigo_products', 'orders').", "needs_confirmation": False}
    if not isinstance(record, dict) or not record:
        return {"ok": False, "result": "Record payload must be a non-empty JSON object.", "needs_confirmation": False}

    cfg_erp = _get_erp_config(config)
    api_base = cfg_erp["api_base"]
    ten = _resolve_tenant(prod, tenant, cfg_erp)

    preview = {
        "product": prod,
        "tenant": ten,
        "table": tbl,
        "mode": op,
        "match_by": match_by or {},
        "record": record,
    }
    if confirm is not True:
        return {
            "ok": False,
            "needs_confirmation": True,
            "preview": preview,
            "result": (
                f"CONFIRMATION_REQUIRED: Ready to {op} entry in {prod} ({ten}) -> table '{tbl}': "
                f"{json.dumps(record, ensure_ascii=False)[:350]}. Ask the user to confirm, then call again with confirm=true."
            ),
        }

    try:
        if prod == "restaurant":
            order_payload = dict(record)
            order_payload.setdefault("id", f"ord_{uuid.uuid4().hex[:10]}")
            order_payload.setdefault("orderNumber", f"ORD-{datetime.now().strftime('%H%M%S')}")
            order_payload.setdefault("timestamp", int(datetime.now().timestamp() * 1000))
            code, body = http_fn("POST", f"{api_base}/api/restaurant/orders", params={"tenant_id": ten}, payload=order_payload)
            if code != 200 or not body.get("ok"):
                return {"ok": False, "result": f"Restaurant order write failed (HTTP {code}): {body}", "needs_confirmation": False}
            return {
                "ok": True,
                "product": prod,
                "tenant": ten,
                "record": order_payload,
                "result": f"Saved restaurant order {order_payload['orderNumber']} in {ten}.",
                "needs_confirmation": False,
            }

        # School or Pharmigo table merge + POST
        if prod == "school":
            code, sync_body = http_fn("GET", f"{api_base}/api/school/sync", params={"tenant_id": ten})
            if code != 200:
                return {"ok": False, "result": f"School sync read before write failed (HTTP {code})", "needs_confirmation": False}
            tables = _school_tables_from_sync(sync_body)
            existing_rows = list(tables.get(tbl) or []) if isinstance(tables.get(tbl), list) else []
        else:  # pharmigo
            code, sync_body = http_fn("GET", f"{api_base}/api/db/sync", params={"tenant": ten})
            if code != 200:
                return {"ok": False, "result": f"Pharmigo sync read before write failed (HTTP {code})", "needs_confirmation": False}
            data_map = sync_body.get("data") if isinstance(sync_body.get("data"), dict) else {}
            existing_rows = list(data_map.get(tbl) or []) if isinstance(data_map.get(tbl), list) else []

        criteria = dict(match_by or {}) or dict(record)
        updated_idx = -1
        for i, row in enumerate(existing_rows):
            if _match_record(row, criteria):
                updated_idx = i
                break

        now_iso = datetime.now().isoformat(timespec="seconds")
        if updated_idx >= 0 and op in {"upsert", "update"}:
            merged = dict(existing_rows[updated_idx])
            merged.update(record)
            merged["updatedAt"] = now_iso
            existing_rows[updated_idx] = merged
            action_taken = "updated"
            saved_rec = merged
        else:
            if op == "update" and updated_idx < 0:
                return {
                    "ok": False,
                    "result": f"No matching existing row found in '{tbl}' to update.",
                    "needs_confirmation": False,
                }
            created = dict(record)
            created.setdefault("id", f"{prod[:3]}_{uuid.uuid4().hex[:10]}")
            created.setdefault("createdAt", now_iso)
            existing_rows.append(created)
            action_taken = "created"
            saved_rec = created

        if prod == "school":
            code, post_body = http_fn(
                "POST",
                f"{api_base}/api/school/update",
                params={"tenant_id": ten},
                payload={"tenant_id": ten, "table": tbl, "data": existing_rows},
            )
        else:
            code, post_body = http_fn(
                "POST",
                f"{api_base}/api/db/update",
                params={"tenant": ten},
                payload={"tenant": ten, "table": tbl, "data": existing_rows},
            )

        if code != 200 or not post_body.get("ok"):
            return {"ok": False, "result": f"ERP write failed (HTTP {code}): {post_body}", "needs_confirmation": False}

        return {
            "ok": True,
            "product": prod,
            "tenant": ten,
            "table": tbl,
            "action": action_taken,
            "record": saved_rec,
            "total_rows": len(existing_rows),
            "result": f"Successfully {action_taken} entry in {prod} ({ten}) table '{tbl}'. Total rows: {len(existing_rows)}.",
            "needs_confirmation": False,
        }
    except Exception as exc:
        return {"ok": False, "result": f"ERP write error: {exc}", "needs_confirmation": False}


TOOL_NAMES = {"erp_get_summary", "erp_search_records", "erp_create_or_update_entry", "erp_admin_analytics"}


def list_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": "erp_get_summary",
            "description": (
                "Get live SaaS summary counts or license status from MBA SoftHub portals "
                "(school, pharmigo, restaurant, shopigo, saas_status, admin)."
            ),
            "args": {
                "product": "string: school | pharmigo | restaurant | shopigo | saas_status | admin",
                "tenant": "optional portal domain e.g. school.mbasofthub.com or custom subdomain",
            },
        },
        {
            "name": "erp_admin_analytics",
            "description": (
                "Master Command Center analytics across all MBA SoftHub SaaS portals and desktop licenses "
                "(active vs trial vs expired, SCH/PHM/RES/SHP breakdown, expiring-soon alerts). Needs MBA Admin Secret."
            ),
            "args": {
                "product_filter": "optional product code filter: SCH | PHM | RES | SHP",
                "status_filter": "optional status filter: active | trial | expired",
            },
        },
        {
            "name": "erp_search_records",
            "description": (
                "Search students, fees, teachers, medicines/products, sales, orders, or customers "
                "inside MBA SoftHub cloud ERP portals."
            ),
            "args": {
                "product": "string (required): school | pharmigo | restaurant | shopigo",
                "query": "string (required) — name, roll number, barcode, phone, or keyword",
                "record_type": "optional filter e.g. students, fees, products, orders",
                "tenant": "optional portal domain",
                "limit": "optional integer max matches (default 10)",
            },
        },
        {
            "name": "erp_create_or_update_entry",
            "description": (
                "Create or update an entry in MBA SoftHub ERP (school tables, pharmigo tables, restaurant orders). "
                "ALWAYS preview first (confirm=false) and only set confirm=true after user confirms."
            ),
            "args": {
                "product": "string (required): school | pharmigo | restaurant",
                "table": "string (required): e.g. students, teachers, fees, pharmigo_products, orders",
                "record": "object (required) — fields to add or update",
                "mode": "optional: upsert | create | update (default upsert)",
                "match_by": "optional object of identifying fields for update (e.g. id or rollNumber)",
                "tenant": "optional portal domain",
                "confirm": "boolean — MUST be true to actually write changes; omit/false to preview",
            },
        },
    ]


def dispatch(name: str, args: dict[str, Any] | None = None, config: dict[str, Any] | None = None) -> dict[str, Any]:
    args = dict(args or {})
    try:
        if name == "erp_get_summary":
            return erp_get_summary(
                product=str(args.get("product") or "school"),
                tenant=args.get("tenant"),
                config=config,
            )
        if name == "erp_admin_analytics":
            return erp_admin_analytics(
                product_filter=str(args.get("product_filter") or ""),
                status_filter=str(args.get("status_filter") or ""),
                config=config,
            )
        if name == "erp_search_records":
            return erp_search_records(
                product=str(args.get("product") or "school"),
                query=str(args.get("query") or ""),
                record_type=args.get("record_type"),
                tenant=args.get("tenant"),
                limit=int(args.get("limit") or 10),
                config=config,
            )
        if name == "erp_create_or_update_entry":
            rec = args.get("record")
            if isinstance(rec, str):
                try:
                    rec = json.loads(rec)
                except Exception:
                    rec = {}
            match_by = args.get("match_by")
            if isinstance(match_by, str):
                try:
                    match_by = json.loads(match_by)
                except Exception:
                    match_by = {}
            return erp_create_or_update_entry(
                product=str(args.get("product") or "school"),
                table=str(args.get("table") or ""),
                record=rec if isinstance(rec, dict) else {},
                mode=str(args.get("mode") or "upsert"),
                match_by=match_by if isinstance(match_by, dict) else None,
                tenant=args.get("tenant"),
                confirm=bool(args.get("confirm") is True),
                config=config,
            )
        return {"ok": False, "result": f"Unknown ERP tool '{name}'.", "needs_confirmation": False}
    except Exception as exc:
        return {"ok": False, "result": f"ERP tool '{name}' failed: {exc}", "needs_confirmation": False}
