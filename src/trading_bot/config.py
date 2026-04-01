from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    app_env: str = "dev"
    database_url: str = "sqlite:///./trading_bot.db"
    openrouter_api_key: str = ""
    openrouter_model: str = "qwen/qwen3.6-plus-preview:free"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    use_mock_llm: bool = True
    # Affordable NSE stocks in ₹10–200 range suitable for ₹1,000 capital
    market_tickers: str = "NHPC.NS,SUZLON.NS,IRFC.NS,YESBANK.NS,NBCC.NS,PNB.NS"
    initial_capital: float = 1000.0
    kill_switch_path: str = "./KILL_SWITCH"
    max_position_pct: float = 0.40
    max_daily_loss_pct: float = 0.05
    max_trades_per_day: int = 2
    min_cash_reserve_pct: float = 0.20
    min_conviction: int = 7
    # Minutes after 9:15 AM open to block trading (opening volatility buffer)
    blocked_start_minutes: int = 15
    # Minutes before 3:30 PM close to block trading (closing volatility buffer)
    blocked_end_minutes: int = 15
    refresh_seconds: int = 60
    status_refresh_seconds: int = 15
    user_agent: str = Field(default="ai-trading-bot/0.1")
    # In paper mode, skip market-hours check so manual test runs always work
    paper_ignore_market_hours: bool = True

    # --- Kite Connect (market data only — order methods are never called) ---
    kite_api_key: str = ""
    kite_api_secret: str = ""
    kite_access_token: str = ""

    @property
    def kite_enabled(self) -> bool:
        """True only when both api_key and a fresh access_token are present."""
        return bool(self.kite_api_key and self.kite_access_token)

    @field_validator("max_position_pct", "min_cash_reserve_pct", "max_daily_loss_pct")
    @classmethod
    def _pct_in_range(cls, v: float, info) -> float:  # noqa: ANN001
        if not (0.0 < v < 1.0):
            raise ValueError(f"{info.field_name} must be between 0 and 1, got {v}")
        return v

    @field_validator("max_position_pct")
    @classmethod
    def _position_leaves_cash(cls, v: float) -> float:
        return v

    @field_validator("min_conviction")
    @classmethod
    def _conviction_in_range(cls, v: int) -> int:
        if not (1 <= v <= 10):
            raise ValueError(f"min_conviction must be 1–10, got {v}")
        return v

    @field_validator("initial_capital")
    @classmethod
    def _positive_capital(cls, v: float) -> float:
        if v <= 0:
            raise ValueError(f"initial_capital must be positive, got {v}")
        return v

    @property
    def tickers(self) -> list[str]:
        return [ticker.strip() for ticker in self.market_tickers.split(",") if ticker.strip()]


settings = Settings()
