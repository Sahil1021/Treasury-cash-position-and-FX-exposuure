select
    merchant_id,
    merchant_name,
    sector,
    home_currency as home_currency_code,
    country_code,
    volume_share,
    payout_schedule,
    onboarded_at as onboarded_date,
    _loaded_at as loaded_at
from {{ source('raw', 'merchants') }}
