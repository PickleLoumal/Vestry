from tests.factories.domain import TransactionFactory
from vestry.domain.entities.transaction import TransactionType


class TestFactories:
    def test_transaction_factory(self):
        transaction = TransactionFactory.build()
        assert transaction.id is not None
        assert transaction.amount > 0
        assert transaction.currency in ["HKD", "USD", "CNY", "JPY"]

    def test_transaction_factory_customization(self):
        transaction = TransactionFactory.build(
            transaction_type=TransactionType.EXPENSE, currency="HKD"
        )
        assert transaction.transaction_type == TransactionType.EXPENSE
        assert transaction.currency == "HKD"
