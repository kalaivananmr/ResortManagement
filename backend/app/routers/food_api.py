"""Food endpoints (A8, B8.11 Food): menu for a stay (public), a booking's meals (guest and staff), staff meal
changes, the kitchen meal sheet, and menu/price administration."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_resort, require_admin, require_employee, require_permission
from app.db import get_db
from app.models_booking import Booking
from app.services import food, otp

public = APIRouter(prefix="/api", tags=["food"])
staff = APIRouter(prefix="/api/staff", tags=["staff: food"], dependencies=[Depends(require_employee)])
admin = APIRouter(prefix="/api/admin/food", tags=["admin: food"], dependencies=[Depends(require_admin)])


def _b(db: Session, ref: str) -> Booking:
    b = db.scalar(select(Booking).where(Booking.booking_reference == ref))
    if b is None:
        raise HTTPException(404, "Booking not found")
    return b


@public.get("/menu")
def menu(check_in: date, check_out: date, db: Session = Depends(get_db)):
    """Meals offered on each date of a stay (D-31), with options and current prices."""
    if check_out <= check_in:
        raise HTTPException(422, "Check-out date must be after the check-in date")
    resort = get_resort(db)
    return {"days": food.menu_for_stay(db, resort, check_in, check_out), "deadline": food.deadline(db, resort, check_in)}


@public.get("/bookings/{ref}/meals")
def my_meals(ref: str, db: Session = Depends(get_db), g: otp.GuestSession = Depends(otp.get_guest)):
    b = _b(db, ref)
    if b.customer_id != g.customer.id:
        raise HTTPException(404, "Booking not found")
    return food.booking_meals(db, get_resort(db), b)


@staff.get("/bookings/{ref}/meals")
def booking_meals(ref: str, db: Session = Depends(get_db), _: CurrentUser = Depends(require_permission("booking.view_all"))):
    return food.booking_meals(db, get_resort(db), _b(db, ref))


class MealsIn(BaseModel):
    meals: list[food.FoodIn] = Field(max_length=200)
    late_change_reason: str | None = Field(default=None, max_length=500)


@staff.put("/bookings/{ref}/meals")
def change_meals(ref: str, body: MealsIn, db: Session = Depends(get_db),
                 user: CurrentUser = Depends(require_permission("booking.amend"))):
    return food.change_meals(db, get_resort(db), _b(db, ref), body.meals, body.late_change_reason, user.user_id,
                             user.permissions)


@staff.get("/kitchen-sheet")
def kitchen_sheet(start: date, end: date, db: Session = Depends(get_db),
                  _: CurrentUser = Depends(require_permission("reports.view"))):
    return food.kitchen_sheet(db, get_resort(db), start, end)


@admin.get("")
def admin_view(db: Session = Depends(get_db)):
    return food.admin_view(db, get_resort(db))


@admin.put("/meals/{meal_id}")
def update_meal(meal_id: int, body: food.MealIn, db: Session = Depends(get_db),
                user: CurrentUser = Depends(require_permission("config.manage"))):
    food.update_meal(db, get_resort(db), meal_id, body, user.user_id)
    return food.admin_view(db, get_resort(db))


@admin.post("/options", status_code=201)
def add_option(body: food.OptionIn, db: Session = Depends(get_db),
               user: CurrentUser = Depends(require_permission("config.manage"))):
    o = food.save_option(db, get_resort(db), body, user.user_id)
    return {"id": o.id}


@admin.put("/options/{option_id}")
def edit_option(option_id: int, body: food.OptionIn, db: Session = Depends(get_db),
                user: CurrentUser = Depends(require_permission("config.manage"))):
    o = food.save_option(db, get_resort(db), body, user.user_id, option_id)
    return {"id": o.id}


@admin.post("/prices", status_code=201)
def set_price(body: food.PriceIn, db: Session = Depends(get_db),
              user: CurrentUser = Depends(require_permission("config.manage"))):
    r = food.set_price(db, get_resort(db), body, user.user_id)
    return {"id": r.id, "amount": r.amount, "pricing_type": r.pricing_type, "valid_from": r.valid_from}
