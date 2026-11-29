"""ORM mappings for the food tables (spec B6.8, B6.12.7, migration 0011)."""
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import BigInteger, ForeignKey
from sqlalchemy.dialects.postgresql import ENUM
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base

_S = {"schema": "resort_app"}
MealType = ENUM("BREAKFAST", "LUNCH", "DINNER", name="meal_type", schema="resort_app", create_type=False)


class FoodMeal(Base):
    __tablename__ = "food_meals"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    resort_id: Mapped[int] = mapped_column(ForeignKey("resort_app.resorts.id"))
    meal_type: Mapped[str] = mapped_column(MealType)
    display_name: Mapped[str]
    is_active: Mapped[bool]
    available_on_arrival_day: Mapped[bool | None]
    available_on_departure_day: Mapped[bool | None]


class FoodMenuOption(Base):
    __tablename__ = "food_menu_options"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    meal_id: Mapped[int] = mapped_column(ForeignKey("resort_app.food_meals.id"))
    option_number: Mapped[int]
    option_name: Mapped[str]
    description: Mapped[str | None]
    is_active: Mapped[bool]


class FoodPricingRule(Base):
    __tablename__ = "food_pricing_rules"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    menu_option_id: Mapped[int] = mapped_column(ForeignKey("resort_app.food_menu_options.id"))
    pricing_type: Mapped[str]
    amount: Mapped[Decimal]
    valid_from: Mapped[date]
    valid_to: Mapped[date | None]
    recorded_at: Mapped[datetime]
    superseded_at: Mapped[datetime | None]
    supersedes_id: Mapped[int | None]


class FoodSelection(Base):
    __tablename__ = "booking_food_selections"
    __table_args__ = _S
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("resort_app.bookings.id"))
    service_date: Mapped[date]
    meal_id: Mapped[int] = mapped_column(ForeignKey("resort_app.food_meals.id"))
    menu_option_id: Mapped[int] = mapped_column(ForeignKey("resort_app.food_menu_options.id"))
    guest_quantity: Mapped[int]
    special_instructions: Mapped[str | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    updated_by_user_id: Mapped[int | None]
