-- Read-only query: thời gian từng giai đoạn (top-level) và tổng thời gian một lượt chấm.
-- Chạy trên executor_db với tài khoản PostgreSQL chỉ có quyền SELECT.
--
-- Mốc lọc: grading_sagas.status = 'DONE' (lượt chấm hoàn tất). Mọi lượt này
-- đều có đủ 5 dòng giai đoạn với trạng thái DONE, nên số lượt ở các dòng
-- khớp nhau; lọc riêng grading_saga_steps.status sẽ lẫn giai đoạn của các
-- lượt chấm thất bại và làm số lượt lệch nhau.
--
-- Dòng 'STEP:*' là bước con của RUN_STEPS: bỏ hẳn ở đây và ở phần tổng thời
-- gian của một lượt chấm để không đếm trùm.
--
-- Dòng ALL là tổng thời gian của một lượt chấm: gom theo saga_id trước rồi
-- mới tính phân vị trên tập các lượt chấm.

WITH phase_dur AS (
    SELECT st.saga_id,
           st.step_name,
           EXTRACT(EPOCH FROM (st.completed_at - st.started_at))::numeric AS dur_s
    FROM grading_saga_steps st
    JOIN grading_sagas s ON s.id = st.saga_id
    WHERE s.status = 'DONE'
      AND s.deleted_at IS NULL
      AND st.deleted_at IS NULL
      AND st.completed_at IS NOT NULL
      AND st.completed_at >= st.started_at
      AND st.step_name NOT LIKE 'STEP:%'
),
run_total AS (
    SELECT saga_id, SUM(dur_s) AS dur_s
    FROM phase_dur
    GROUP BY saga_id
),
samples AS (
    SELECT 1 AS ord, step_name AS grp, dur_s
    FROM phase_dur
    UNION ALL
    SELECT 2, 'ALL', dur_s
    FROM run_total
)
SELECT grp AS step_name,
       count(*) AS so_lan,
       round(avg(dur_s), 3) AS avg_s,
       round(percentile_cont(0.50) WITHIN GROUP (ORDER BY dur_s)::numeric, 3) AS p50_s,
       round(percentile_cont(0.95) WITHIN GROUP (ORDER BY dur_s)::numeric, 3) AS p95_s,
       round(percentile_cont(0.99) WITHIN GROUP (ORDER BY dur_s)::numeric, 3) AS p99_s,
       round(max(dur_s), 3) AS max_s
FROM samples
GROUP BY ord, grp
ORDER BY ord, avg_s DESC;
