-- Keep additive components. A BI client must aggregate before dividing.
with facts as (
    select *, case when outcome = 'delivered' then 1 else 0 end as done
    from {{ ref('orders') }}
), contributions as (
    select placed_day as business_day, zone, 1 as placed, 1-done as cancelled,
           done as cohort_delivered, 0 as handovers,
           case when done = 1 and elapsed_s <= quote_s then 1 else 0 end as on_time,
           case when done = 1 and elapsed_s <= 1200 then 1 else 0 end as within_20,
           done * elapsed_s as travel_seconds, done * quote_s as quoted_seconds,
           case when done = 1 and placed_day <> closed_day then 1 else 0 end as overnight,
           late_flag as delayed_updates
    from facts
    union all
    select closed_day, zone, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0
    from facts where done = 1
)
select business_day, zone, sum(placed) as placed, sum(cancelled) as cancelled,
       sum(cohort_delivered) as cohort_delivered, sum(handovers) as handovers,
       sum(on_time) as on_time, sum(within_20) as within_20,
       sum(travel_seconds) as travel_seconds, sum(quoted_seconds) as quoted_seconds,
       sum(overnight) as overnight, sum(delayed_updates) as delayed_updates
from contributions group by business_day, zone
