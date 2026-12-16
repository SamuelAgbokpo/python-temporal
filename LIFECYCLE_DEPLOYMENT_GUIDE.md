# Deployment Guide: Employee Lifecycle Automation

This guide covers deploying the Employee Lifecycle Automation platform to production.

## Prerequisites

- Python 3.11+
- Temporal server (self-hosted or Temporal Cloud)
- Docker (optional, for containerization)
- Reverse proxy (nginx, Apache, or cloud load balancer)
- SSL/TLS certificates

## Local Development

### Setup

```bash
# 1. Clone repository
cd platform-temporal

# 2. Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Copy and configure .env
cp .env.example .env
# Edit .env with your credentials

# 5. Start Temporal (if local)
docker run -it -p 7233:7233 --name temporal temporaltech/auto-setup:latest

# 6. Run application
python app/lifecycle_main.py
```

### Verify Installation

```bash
# Check API health
curl http://localhost:8000/health

# View Temporal UI (if running)
# Open browser to http://localhost:8081
```

---

## Docker Deployment

### Dockerfile

Create `Dockerfile`:

```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY . .

# Set environment variables
ENV PYTHONUNBUFFERED=1
ENV LOG_LEVEL=INFO

# Expose API port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"

# Run application
CMD ["python", "app/lifecycle_main.py"]
```

### Docker Compose

Create `docker-compose.yml`:

```yaml
version: '3.8'

services:
  # Temporal server
  temporal:
    image: temporaltech/auto-setup:latest
    ports:
      - "7233:7233"
      - "8081:8081"  # Temporal UI
    environment:
      - DB=sqlite
    volumes:
      - temporal_data:/var/lib/temporal
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8081"]
      interval: 30s
      timeout: 10s
      retries: 3

  # Lifecycle automation API
  lifecycle-api:
    build: .
    ports:
      - "8000:8000"
    environment:
      - TEMPORAL_ADDRESS=temporal:7233
      - TEMPORAL_NAMESPACE=default
      - TEMPORAL_TASK_QUEUE=lifecycle-task-queue
      - SLACK_BOT_TOKEN=${SLACK_BOT_TOKEN}
      - GITHUB_TOKEN=${GITHUB_TOKEN}
      - ZOHO_CLIENT_ID=${ZOHO_CLIENT_ID}
      - ZOHO_CLIENT_SECRET=${ZOHO_CLIENT_SECRET}
      - ZOHO_REFRESH_TOKEN=${ZOHO_REFRESH_TOKEN}
      - ZOHO_ORG_ID=${ZOHO_ORG_ID}
      - VPN_API_URL=${VPN_API_URL}
      - VPN_API_KEY=${VPN_API_KEY}
      - CLICKUP_TOKEN=${CLICKUP_TOKEN}
      - CLICKUP_WEBHOOK_SECRET=${CLICKUP_WEBHOOK_SECRET}
      - LOG_LEVEL=INFO
    depends_on:
      temporal:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8000/health"]
      interval: 30s
      timeout: 10s
      retries: 3

volumes:
  temporal_data:
```

### Build and Run

```bash
# Build image
docker build -t lifecycle-automation:latest .

# Run with Docker Compose
docker-compose up -d

# View logs
docker-compose logs -f lifecycle-api

# Stop services
docker-compose down
```

---

## Kubernetes Deployment

### ConfigMap for Configuration

Create `k8s/configmap.yaml`:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: lifecycle-config
  namespace: default
data:
  TEMPORAL_ADDRESS: "temporal:7233"
  TEMPORAL_NAMESPACE: "default"
  TEMPORAL_TASK_QUEUE: "lifecycle-task-queue"
  LOG_LEVEL: "INFO"
```

### Secret for Credentials

Create `k8s/secret.yaml`:

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: lifecycle-secrets
  namespace: default
type: Opaque
stringData:
  SLACK_BOT_TOKEN: "xoxb-..."
  GITHUB_TOKEN: "ghp_..."
  ZOHO_CLIENT_ID: "..."
  ZOHO_CLIENT_SECRET: "..."
  ZOHO_REFRESH_TOKEN: "..."
  ZOHO_ORG_ID: "..."
  VPN_API_URL: "https://..."
  VPN_API_KEY: "..."
  CLICKUP_TOKEN: "pk_..."
  CLICKUP_WEBHOOK_SECRET: "..."
```

### Deployment

Create `k8s/deployment.yaml`:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: lifecycle-automation
  namespace: default
spec:
  replicas: 3
  selector:
    matchLabels:
      app: lifecycle-automation
  template:
    metadata:
      labels:
        app: lifecycle-automation
    spec:
      containers:
      - name: api
        image: lifecycle-automation:latest
        imagePullPolicy: Always
        ports:
        - containerPort: 8000
          name: http
        envFrom:
        - configMapRef:
            name: lifecycle-config
        - secretRef:
            name: lifecycle-secrets
        livenessProbe:
          httpGet:
            path: /health
            port: 8000
          initialDelaySeconds: 10
          periodSeconds: 30
        readinessProbe:
          httpGet:
            path: /health
            port: 8000
          initialDelaySeconds: 5
          periodSeconds: 10
        resources:
          requests:
            cpu: "100m"
            memory: "256Mi"
          limits:
            cpu: "500m"
            memory: "512Mi"
---
apiVersion: v1
kind: Service
metadata:
  name: lifecycle-service
  namespace: default
spec:
  selector:
    app: lifecycle-automation
  type: LoadBalancer
  ports:
  - port: 80
    targetPort: 8000
```

### Deploy to Kubernetes

```bash
# Apply configurations
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/secret.yaml
kubectl apply -f k8s/deployment.yaml

# Check deployment
kubectl get deployments
kubectl get pods
kubectl get svc

# View logs
kubectl logs -f deployment/lifecycle-automation

# Scale deployment
kubectl scale deployment lifecycle-automation --replicas=5
```

---

## Reverse Proxy Configuration

### Nginx

Create `/etc/nginx/sites-available/lifecycle`:

```nginx
upstream lifecycle_backend {
    server localhost:8000;
    keepalive 32;
}

server {
    listen 80;
    server_name lifecycle.company.com;
    
    # Redirect to HTTPS
    return 301 https://$server_name$request_uri;
}

server {
    listen 443 ssl http2;
    server_name lifecycle.company.com;
    
    ssl_certificate /etc/letsencrypt/live/lifecycle.company.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/lifecycle.company.com/privkey.pem;
    
    # Security headers
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-XSS-Protection "1; mode=block" always;
    
    # Proxy to backend
    location / {
        proxy_pass http://lifecycle_backend;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        
        # Timeouts for long-running requests
        proxy_connect_timeout 60s;
        proxy_send_timeout 60s;
        proxy_read_timeout 60s;
    }
}
```

Enable site:

```bash
sudo ln -s /etc/nginx/sites-available/lifecycle /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx
```

---

## Environment Configuration

### Production .env

```env
# Temporal
TEMPORAL_ADDRESS=temporal.company.com:7233
TEMPORAL_NAMESPACE=default
TEMPORAL_TASK_QUEUE=lifecycle-task-queue

# Slack
SLACK_BOT_TOKEN=xoxb-[production-token]
SLACK_WORKSPACE_ID=T[PROD_ID]
SLACK_NOTIFICATION_CHANNEL=#onboarding-automation

# GitHub
GITHUB_TOKEN=ghp_[production-token]
GITHUB_ORG=your-org-name

# Zoho
ZOHO_CLIENT_ID=[production-id]
ZOHO_CLIENT_SECRET=[production-secret]
ZOHO_REFRESH_TOKEN=[production-token]
ZOHO_ORG_ID=[production-org]
ZOHO_DOMAIN=com

# VPN
VPN_API_URL=https://vpn.company.com/api
VPN_API_KEY=[production-key]
VPN_PROVIDER=forticlient

# ClickUp
CLICKUP_TOKEN=pk_[production-token]
CLICKUP_WEBHOOK_SECRET=[production-secret-key]

# API
API_HOST=0.0.0.0
API_PORT=8000
LOG_LEVEL=WARNING  # Reduce noise in production
DEBUG=false
```

---

## Monitoring & Logging

### Structured Logging

Logs are structured with JSON format for easier parsing:

```bash
# View logs in real-time
docker-compose logs -f lifecycle-api

# Filter by level
docker-compose logs lifecycle-api | grep ERROR

# View in Kubernetes
kubectl logs deployment/lifecycle-automation --tail=100 -f
```

### Health Monitoring

```bash
# Check API health
curl https://lifecycle.company.com/health

# Set up monitoring (example with curl cron)
*/5 * * * * curl -f https://lifecycle.company.com/health || send_alert
```

### Temporal UI

Access Temporal UI for workflow monitoring:

```
https://temporal-ui.company.com:8081
```

### Metrics

Key metrics to monitor:

- Workflow execution duration
- Activity success/failure rates
- Queue depth
- API response times
- External service availability

---

## Backup & Recovery

### Temporal Persistence

For production, use persistent database:

```bash
# Use PostgreSQL for Temporal
docker run -d \
  --name temporal-db \
  -e POSTGRES_PASSWORD=password \
  postgres:15

# Update Temporal to use PostgreSQL
docker run -d \
  --name temporal \
  -e DB=postgresql \
  -e DB_PORT=5432 \
  -e POSTGRES_USER=temporal \
  -e POSTGRES_PWD=password \
  temporaltech/auto-setup:latest
```

### Database Backups

```bash
# Backup PostgreSQL
pg_dump -U temporal temporal > temporal_backup.sql

# Restore
psql -U temporal temporal < temporal_backup.sql
```

---

## Scaling

### Horizontal Scaling

The application is stateless and can be scaled horizontally:

```bash
# Docker Compose
docker-compose up -d --scale lifecycle-api=3

# Kubernetes
kubectl scale deployment lifecycle-automation --replicas=10
```

### Load Balancing

- Use load balancer for multiple instances
- ClickUp webhooks are routed to any available instance
- Workflow state is maintained by Temporal, not by API instances

---

## Security Checklist

- [ ] All secrets in environment variables
- [ ] HTTPS/TLS enabled with valid certificates
- [ ] Webhook signature validation enabled
- [ ] Firewall rules configured
- [ ] Database credentials secured
- [ ] Regular credential rotation schedule
- [ ] Audit logging enabled
- [ ] Rate limiting configured (if needed)
- [ ] CORS configured properly
- [ ] API authentication/authorization (if exposing API directly)

---

## Troubleshooting

### Connection Issues

```bash
# Check Temporal connectivity
telnet temporal.company.com 7233

# Check external services
curl -v https://slack.com/api/api.test -H "Authorization: Bearer $SLACK_BOT_TOKEN"
```

### Performance Issues

1. Check Temporal queue depth
2. Monitor database connection pool
3. Review activity logs for slow operations
4. Check external service latency

### Webhook Issues

1. Verify webhook URL is accessible
2. Check firewall rules
3. Verify TLS certificate validity
4. Check rate limiting

---

## Maintenance

### Regular Tasks

- **Daily:** Monitor logs and metrics
- **Weekly:** Check workflow success rates
- **Monthly:** Review and rotate credentials
- **Quarterly:** Update dependencies
- **Annually:** Plan capacity

### Updates

```bash
# Update dependencies
pip install -r requirements.txt --upgrade

# Rebuild Docker image
docker build -t lifecycle-automation:latest .

# Redeploy with zero downtime
kubectl set image deployment/lifecycle-automation \
  api=lifecycle-automation:latest \
  --record
```

---

## Support & Debugging

### Enable Debug Logging

```env
LOG_LEVEL=DEBUG
DEBUG=true
```

### View Workflow Execution

1. Open Temporal UI
2. Search for workflow ID: `onboarding-*` or `offboarding-*`
3. Check execution history
4. Review activity results

### Collect Logs for Support

```bash
# Collect all relevant logs
docker-compose logs > logs.txt
kubectl logs -l app=lifecycle-automation > k8s_logs.txt

# Temporal logs
docker logs temporal > temporal_logs.txt
```
