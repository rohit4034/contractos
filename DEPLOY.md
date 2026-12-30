# Deploy steps (parent browser — subagent cannot browse)
State 31 Dec 2026 v1.1.0: code complete, 22/22 tests, dogfood gate PASS 5/5,
synced to Oracle /home/opc/projects/contractos, superadmin + Resend + NIM env in
.deploy/contractos.env (chmod 600, bind-mounted by compose).
1. GitHub: public repo `rohit4034/contractos` (parent creating) -> push local main.
   If repo must be added to Muse's GitHub App selection for connector push, do that,
   else push via browser upload / git with saved login.
2. Spaceship DNS: A record `contractos` -> 92.4.95.219 (parent doing).
3. Dokploy: project `contractos` -> compose service from GitHub repo main,
   `./docker-compose.yml`; domain contractos.shiptek.space -> web:8080 HTTPS; Deploy.
   Compose bind-mounts /home/opc/projects/contractos/.deploy/contractos.env
   (NVIDIA_API_KEY, RESEND_API_KEY, RESEND_FROM_EMAIL, CONTRACTOS_APP_URL,
   CONTRACTOS_SUPERADMIN_EMAIL/PASSWORD) — no Dokploy env paste needed.
4. Verify: /health (store, mailer_available, ai.decision_available, embedding backend),
   /, /signup, /login, superadmin login -> /dashboard, /admin, /review-ui,
   /.well-known/agent-card.json. Superadmin password is only in server .deploy env;
   Rohit can reset via /login Forgot password (Resend) or read it server-side.
