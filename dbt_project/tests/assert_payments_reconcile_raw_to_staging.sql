-- Every distinct raw payment_id must end up either in stg_payments or in the quarantine,
-- never in both and never lost. Returns a row if the counts disagree.

with raw_ids as (

    select count(distinct payment_id) as n from {{ source('raw', 'payments') }}

),

clean as (

    select count(*) as n from {{ ref('stg_payments') }}

),

rejected as (

    select count(*) as n from {{ ref('stg_payments_rejected') }}

)

select
    raw_ids.n as raw_distinct_ids,
    clean.n as clean_payments,
    rejected.n as rejected_payments
from raw_ids
cross join clean
cross join rejected
where raw_ids.n != clean.n + rejected.n
