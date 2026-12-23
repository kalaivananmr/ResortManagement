"""CR-2 (1 Dec 2026): user access configuration.

Every menu of the staff portal is listed here once: label, group, page path, who has it by default (from the
user's roles and their permissions), the permissions the page needs, and the API paths that belong to it.
The administrator can then add or remove any menu for any user (table user_menu_access):

* added   -> the menu shows, and the user is given the permissions the page needs (`grants`);
             an Administration page's API (/api/admin/...) is opened to them for that page's paths only;
* removed -> the menu is hidden, the page is refused, and the API paths of that menu answer 403.

A new menu is added by adding one line here and its page route in the frontend; it then appears on the
User access configuration page for every user automatically, with its role default.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

ADMIN = "ADMIN"


@dataclass(frozen=True)
class Menu:
    code: str
    label: str
    group: str                      # "" = top of the sidebar
    path: str                       # page route in the frontend
    default: Callable[[set[str], set[str]], bool]   # (roles, permissions) -> has it without an override
    grants: tuple[str, ...] = ()    # permissions the page needs; given to a user the menu is added for
    api: tuple[str, ...] = ()       # API path prefixes that belong only to this menu (or to menus sharing them)
    grantable: bool = True          # False: cannot be given to a non-administrator
    removable: bool = True          # False: cannot be taken from an administrator (avoids a lock-out)
    default_text: str = ""          # who has it by default, for the configuration page

    def out(self) -> dict:
        return {"code": self.code, "label": self.label, "group": self.group, "path": self.path}


def _all(*perms: str) -> Callable[[set[str], set[str]], bool]:
    return lambda roles, p: all(x in p for x in perms)


def _admin(roles: set[str], _p: set[str]) -> bool:
    return ADMIN in roles


def _everyone(_r: set[str], _p: set[str]) -> bool:
    return True


VA = "booking.view_all"
M = Menu
MENUS: list[Menu] = [
    M("dashboard", "Dashboard", "", "/", _everyone, removable=False, default_text="Everyone"),
    M("house_rules", "House rules", "", "/house-rules", _everyone, default_text="Everyone"),
    M("occupancy", "Occupancy & ages", "", "/occupancy", _all("occupancy.check"), ("occupancy.check",),
      ("/api/occupancy",), default_text="All staff"),
    # ---- Bookings
    M("front_desk", "Front desk", "Bookings", "/front-desk", _all(VA, "booking.check_in_out"),
      (VA, "booking.check_in_out"), ("/api/staff/front-desk", "/api/staff/late-arrivals"), default_text="All staff"),
    M("enquiries", "Enquiries", "Bookings", "/enquiries", _all(VA, "enquiry.manage"), (VA, "enquiry.manage"),
      ("/api/staff/enquiries",), default_text="All staff"),
    M("whatsapp", "WhatsApp inbox", "Bookings", "/whatsapp", _all(VA, "enquiry.manage"), (VA, "enquiry.manage"),
      ("/api/staff/whatsapp",), default_text="All staff"),
    M("availability", "Availability", "Bookings", "/availability", _all(VA), (VA,), ("/api/staff/availability",),
      default_text="All staff"),
    M("new_booking", "New phone booking", "Bookings", "/new-booking", _all(VA, "booking.create_on_behalf"),
      (VA, "booking.create_on_behalf"), ("/api/staff/quotes", "/api/staff/enquiries"), default_text="All staff"),
    M("bookings", "Bookings & holds", "Bookings", "/bookings", _all(VA), (VA,), ("/api/staff/hold-activity",),
      default_text="All staff"),
    M("requests", "Guest requests", "Bookings", "/requests", _all(VA), (VA,), ("/api/staff/requests",),
      default_text="All staff"),
    M("date_blocks", "Date blocks", "Bookings", "/date-blocks", _all(VA, "date_block.manage"),
      (VA, "date_block.manage"), ("/api/staff/date-blocks",), default_text="All staff"),
    # ---- Payments
    M("payment_links", "Payment links", "Payments", "/payment-links", _all(VA, "payment_link.manage"),
      (VA, "payment_link.manage"), ("/api/staff/payment-links",), default_text="All staff"),
    M("offline_payments", "Offline payments", "Payments", "/offline-payments", _all(VA, "payment.verify_offline"),
      (VA, "payment.verify_offline", "payment.record_offline"), ("/api/staff/offline-payments",),
      default_text="All staff"),
    M("reconciliation", "Reconciliation", "Payments", "/reconciliation", _all(VA, "finance.reconcile"),
      (VA, "finance.reconcile"), ("/api/finance/reconciliation",), default_text="Accounts, Administrator"),
    M("accounts", "Accounts", "Payments", "/accounts", _all("accounts.manage"), ("accounts.manage",),
      ("/api/finance/accounts",), default_text="Accounts, Administrator"),
    # 10 Dec 2026: day-to-day expenses entered at the resort (no income or profit shown); the front desk app
    M("expenses", "Expenses", "Payments", "/expenses", _all("expenses.enter"), ("expenses.enter",),
      ("/api/staff/expenses",), default_text="Administrator, front desk app (can be given to any user)"),
    M("reports", "Reports", "Payments", "/reports", _all(VA, "reports.view"), (VA, "reports.view"),
      ("/api/reports",), default_text="All staff"),
    M("kitchen_sheet", "Kitchen meal sheet", "Payments", "/kitchen-sheet", _all(VA, "reports.view"),
      (VA, "reports.view"), ("/api/staff/kitchen-sheet",), default_text="All staff"),
    # ---- Administration (Administrator by default; can be given to other staff page by page)
    M("configuration", "Resort configuration", "Administration", "/admin/configuration", _admin, ("config.manage",),
      ("/api/admin/configuration", "/api/admin/resort", "/api/admin/branding"), default_text="Administrator"),
    M("pricing", "Villa & pricing", "Administration", "/admin/pricing", _admin, ("config.manage",),
      ("/api/admin/rooms", "/api/admin/room-types", "/api/admin/whole-property", "/api/admin/price-list",
       "/api/admin/history", "/api/admin/pricing-rules", "/api/admin/special-dates", "/api/admin/guest-charges",
       "/api/admin/tax-rules"), default_text="Administrator"),
    M("food", "Food menu", "Administration", "/admin/food", _admin, ("config.manage", "food.override_deadline"),
      ("/api/admin/food",), default_text="Administrator"),
    M("chatbot", "Chatbot & messages", "Administration", "/admin/chatbot", _admin, ("config.manage",),
      ("/api/admin/chatbot", "/api/admin/notification-templates"), default_text="Administrator"),
    M("discounts", "Discounts", "Administration", "/admin/discounts", _admin, ("discount.manage",),
      ("/api/admin/discounts",), default_text="Administrator"),
    M("privacy", "Privacy & retention", "Administration", "/admin/privacy", _admin, ("privacy.manage",),
      ("/api/admin/privacy",), default_text="Administrator"),
    M("health", "System health", "Administration", "/admin/health", _admin, ("system.health",),
      ("/api/admin/health",), default_text="Administrator"),
    M("cancellation_policy", "Cancellation policy", "Administration", "/admin/cancellation-policy", _admin,
      ("config.manage",), ("/api/admin/cancellation-policies",), default_text="Administrator"),
    M("terms", "Terms & house rules", "Administration", "/admin/terms", _admin, ("terms.manage",),
      ("/api/admin/terms",), default_text="Administrator"),
    M("user_access", "User access configuration", "Administration", "/admin/access", _admin, ("users.manage",),
      ("/api/admin/access", "/api/admin/user-access"), grantable=False, removable=False,
      default_text="Administrator only (cannot be given to others or taken away)"),
    M("audit", "Audit log", "Administration", "/admin/audit", _admin, ("audit.view",), ("/api/admin/audit-logs",),
      default_text="Administrator"),
    M("refunds", "Refund approvals", "Administration", "/admin/refunds", _admin, ("refund.approve",),
      ("/api/admin/refunds",), default_text="Administrator"),
    M("sms_outbox", "Message outbox", "Administration", "/admin/sms-outbox", _admin, (), ("/api/admin/sms-outbox",),
      default_text="Administrator"),
]
BY_CODE: dict[str, Menu] = {m.code: m for m in MENUS}
assert len(BY_CODE) == len(MENUS), "menu codes must be unique"


@dataclass
class Access:
    menus: set[str] = field(default_factory=set)
    extra_permissions: set[str] = field(default_factory=set)


def effective(roles: set[str], permissions: set[str], overrides: dict[str, bool]) -> Access:
    """The user's menus: role defaults, then the administrator's additions and removals."""
    out = Access()
    is_admin = ADMIN in roles
    for m in MENUS:
        has = m.default(roles, permissions)
        o = overrides.get(m.code)
        if o is True and (m.grantable or is_admin):
            has = True
        elif o is False and not (is_admin and not m.removable):
            has = False
        if has:
            out.menus.add(m.code)
            if o is True:
                out.extra_permissions.update(m.grants)
    return out


def _matches(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/") or path.startswith(prefix + "?")


def menus_for_path(path: str) -> list[Menu]:
    return [m for m in MENUS if any(_matches(path, p) for p in m.api)]


def path_allowed(path: str, user_menus: set[str]) -> bool | None:
    """True / False when the path belongs to one or more menus; None when no menu claims it."""
    owners = menus_for_path(path)
    if not owners:
        return None
    return any(m.code in user_menus for m in owners)
