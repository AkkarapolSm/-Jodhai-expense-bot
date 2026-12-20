from datetime import datetime
from typing import Literal, Optional
from pydantic import BaseModel, Field


class ParsedTransaction(BaseModel):
    is_payment: bool = True
    tx_date: Optional[datetime] = None
    source_app: str = Field(default="Unknown", description="e.g., K PLUS, SCB, GrabFood, Steam")
    bank_name: Optional[str] = Field(default=None, description="e.g., KBank, SCB, KTB, BBL, TrueMoney")
    account_no: Optional[str] = Field(default=None, description="Masked account number e.g. xxx-x-x0366-x")
    merchant: str = Field(default="Unknown")
    amount: float = 0.0
    currency: str = "THB"
    tx_type: Literal["expense", "income", "transfer"] = "expense"
    category: str = "อื่นๆ"
    reference_id: Optional[str] = None
    current_balance: Optional[float] = None
    note: Optional[str] = None
    confidence: float = 0.5
