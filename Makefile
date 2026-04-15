.PHONY: deploy dev destroy clean

deploy:
	@echo "Packaging backend (linux x86_64, Python 3.11)..."
	cd backend && rm -rf layers/common/python && mkdir -p layers/common/python
	cd backend && pip install -r requirements.txt -t layers/common/python \
		--platform manylinux2014_x86_64 --python-version 3.11 --only-binary=:all:
	cp backend/layers/common/python_src/*.py backend/layers/common/python/ 2>/dev/null || true
	@echo "Deploying infrastructure (pass 1)..."
	cd infra && npx cdk deploy --all --require-approval never --outputs-file cdk-outputs.json
	@echo "Building frontend with API URL..."
	$(eval API_URL := $(shell python3 -c "import json; print(json.load(open('infra/cdk-outputs.json'))['StockMasterStack']['ApiUrl'])"))
	cd frontend && npm ci && VITE_API_URL=$(API_URL) npm run build
	@echo "Deploying frontend (pass 2)..."
	cd infra && npx cdk deploy --all --require-approval never
	@echo "Done! Site URL:"
	@python3 -c "import json; print(json.load(open('infra/cdk-outputs.json'))['StockMasterStack']['CloudFrontURL'])"

dev:
	cd frontend && npm run dev

destroy:
	cd infra && npx cdk destroy --all --force

clean:
	rm -rf frontend/dist backend/layers/common/python infra/cdk.out infra/cdk-outputs.json
