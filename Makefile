.PHONY: up down logs seed test eval

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

seed:
	docker compose exec -T api uv run --frozen --no-dev python -m copilot.ads.seed

test:
	cd backend && uv run pytest

eval:
	cd backend && uv run python -m evals.run_evals
