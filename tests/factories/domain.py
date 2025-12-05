from polyfactory.factories.dataclass_factory import DataclassFactory
from polyfactory.factories.pydantic_factory import ModelFactory
from vestry.domain.entities.transaction import Transaction, TransactionType
from vestry.domain.entities.portfolio import Portfolio
from decimal import Decimal
from datetime import date, datetime
import random

class TransactionFactory(DataclassFactory[Transaction]):
    __model__ = Transaction

    @classmethod
    def amount(cls) -> Decimal:
        return Decimal(str(round(random.uniform(10.0, 5000.0), 2)))

    @classmethod
    def transaction_type(cls) -> TransactionType:
        return random.choice(list(TransactionType))

    @classmethod
    def currency(cls) -> str:
        return random.choice(["HKD", "USD", "CNY", "JPY"])

    @classmethod
    def date(cls) -> date:
        return date.today()

