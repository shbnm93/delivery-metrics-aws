with totals as (
    select sum(placed) as demand, sum(handovers) as drops,
           sum(cohort_delivered) as fulfilled
    from {{ ref('daily') }}
)
select * from totals where drops <> fulfilled or demand is null
   or demand <> (select count(distinct order_id) from {{ ref('raw_orders') }})
   or demand <> (select count(*) from {{ ref('orders') }})
