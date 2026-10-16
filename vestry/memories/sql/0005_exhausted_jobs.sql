UPDATE jobs
SET status='budget_exhausted', retry_at=NULL
WHERE status='error'
  AND last_error LIKE 'Memory job background budget exhausted%';
