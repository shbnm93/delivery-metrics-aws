select * from {{ ref('daily') }}
where placed <> cancelled + cohort_delivered
   or on_time > cohort_delivered or within_20 > cohort_delivered
   or overnight > cohort_delivered or delayed_updates > placed
