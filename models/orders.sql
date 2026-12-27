-- A correction wins by source revision, irrespective of arrival order.
with ranked as (
    select *, row_number() over (partition by order_id order by revision desc) as rn
    from {{ ref('raw_orders') }}
)
select order_id, revision, zone, placed_day, closed_day, outcome, elapsed_s, quote_s, late_flag
from ranked where rn = 1
