# Sai SmartRetail

Single-store retail management and e-commerce platform connecting the **Manager**, **Employee POS**, and **Customer Storefront** portals to one FastAPI backend and one PostgreSQL database so online and in-store sales share the same live inventory.

> **Security warning:** On first startup (or after running `reset_database.py`), the backend creates the default manager account from `DEFAULT_MANAGER_EMAIL` / `DEFAULT_MANAGER_PASSWORD` (default `manager@sairetail.com` / `Manager@123`). **Change this default password immediately before any public deployment** (via **Shop Settings → Change Password** or `/change-password`).

## Default Store & Manager Settings (`backend/.env`)

```env
ENVIRONMENT=development
STORE_NAME="Sai SmartRetail"
DEFAULT_MANAGER_NAME="Store Manager"
DEFAULT_MANAGER_EMAIL=manager@sairetail.com
DEFAULT_MANAGER_PASSWORD=Manager@123
```

The startup bootstrap (`app/core/bootstrap.py`) is idempotent:
- If no shop row exists, it creates `Sai SmartRetail` (`slug="sai-smartretail"`).
- If the default manager email does not exist, it creates the manager linked to that store.
- If the manager already exists, it does **nothing** (it never overwrites a changed password).

Only **customers** can register publicly (`/register/customer` → `POST /api/auth/register/customer`). Employees are created exclusively by the manager inside `/manager/employees` with a temporary password and forced password change on first login.

## Setup & Run

### Backend (FastAPI)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8001
```

- Health check: <http://127.0.0.1:8001/api/health>
- Store info: <http://127.0.0.1:8001/api/store>
- OpenAPI docs: <http://127.0.0.1:8001/docs>

*(Port `8001` is recommended locally on Windows if Docker/WSL occupies port `8000`.)*

### Frontend (React + Vite + TypeScript)

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open <http://localhost:5173>.

## Reset Database Script

Wipes **all** application rows (`TRUNCATE ... RESTART IDENTITY CASCADE`, preserving schema and `alembic_version`), then re-bootstraps the single `Sai SmartRetail` store and the default manager account.

- Requires `--yes` to execute.
- Prints the database hostname (never credentials).
- Refuses to run when `ENVIRONMENT=production` (or `APP_ENV=production`).

```powershell
# Empty store (only Sai SmartRetail + default manager)
cd backend
.venv\Scripts\python.exe scripts/reset_database.py --yes

# With sample categories, suppliers, and ~20 products
.venv\Scripts\python.exe scripts/reset_database.py --yes --with-sample-data
```

## Key Routes

- `/` — Landing page
- `/login` — Single login page for customer, employee, and manager
- `/register/customer` — Public customer registration (auto-login → `/shop`)
- `/change-password` — Forced password change for new/reset employees and voluntary change for manager
- `/shop` — Single-store customer storefront (`/shop/products`, `/shop/products/:id`, `/shop/cart`, `/shop/checkout`, `/shop/orders`, `/shop/orders/:id`, `/shop/account`); legacy `/shops` redirects to `/shop`
- `/manager/*` — Manager portal (dashboard, online orders, products, inventory, categories, employees, suppliers, stock history, shop settings)
- `/employee/*` — Employee POS portal (overview, barcode billing, online orders, sales history, returns)

## Tests

```powershell
cd backend
.venv\Scripts\pytest.exe -v
```

## Troubleshooting Barcodes

If a scanned barcode fails lookup on the POS Billing page, run the debug helper to inspect normalization, check-digit validity, exact vs. UPC-A/EAN-13 equivalent matches, product status, and stock:

```powershell
cd backend
.venv\Scripts\python.exe -m scripts.check_barcode 11223115
```

Common causes:
- **Single-frame misread:** The camera scanner now requires the same barcode in 2 consecutive frames and validates EAN-13, EAN-8, and UPC-A check digits.
- **UPC-A vs EAN-13:** 12-digit UPC-A codes automatically match 13-digit EAN-13 codes with a leading `0` (and vice versa).
- **Out of stock or Past product:** The POS now reports `"<Product> is out of stock."` or `"<Product> is a past product. Ask the manager to restock it."` instead of a generic not-found error.
- **Unknown barcode:** Use the **Add this product** button shown beneath the barcode input to open the drawer pre-filled with the catalog or manual form.
- **Internal Code 128 barcodes (`SR000001`–`SR000201`):** OpenCV's built-in barcode detector supports EAN/UPC only, so the backend pairs OpenCV preprocessing with **`zxing-cpp`** to decode Code 128 labels. USB scanners type alphanumeric Code 128 characters directly as long as Code 128 symbology is enabled in the scanner's settings (enabled by default on almost all scanners).
- **Check-digit rule:** EAN-13, EAN-8, and UPC-A check digits are strictly validated **only** for numeric 8/12/13-digit codes; alphanumeric internal codes like `SR000076` are never put through the EAN/UPC check-digit check.
