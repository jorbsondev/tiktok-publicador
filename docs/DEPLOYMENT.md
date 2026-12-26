# Implantação em Linux

1. Servidor com Docker e Compose, domínio apontado e portas 80/443 abertas.
2. `.env`: `APP_ENV=production`, `APP_BASE_URL=https://SEU_DOMINIO`, segredos gerados, `HTTP_PORT=80`, `HTTPS_PORT=443`, `NGINX_CONF=./nginx/https.conf`. Restrinja com `chmod 600 .env`.
3. Certificado (com a porta 80 livre):
   ```sh
   sudo certbot certonly --standalone -d SEU_DOMINIO
   mkdir -p nginx/certs
   sudo cp -L /etc/letsencrypt/live/SEU_DOMINIO/{fullchain,privkey}.pem nginx/certs/
   sed 's/SEU_DOMINIO/seu.dominio.com/' nginx/https.conf.example > nginx/https.conf
   ```
   Na renovação, copie os arquivos de novo e rode `docker compose exec nginx nginx -s reload`.
4. `docker compose up -d --build --wait` e crie o usuário com `docker compose exec web python -m scripts.create_user NOME`.

**Atualizar:** `git pull && docker compose up -d --build --wait`.

**Backup:** guarde também o `.env`, em local seguro.

```sh
docker compose exec -T db pg_dump -U tiktok -Fc tiktok_publisher > backup.dump
docker run --rm -v tiktok-publisher_storage:/s -v "$PWD":/b alpine tar czf /b/videos.tgz -C /s .
```

**Reinício:** os serviços voltam sozinhos. Publicações com atraso maior que `SCHEDULER_MAX_DELAY_MINUTES` pedem confirmação em vez de sair fora de hora.

**Escala:** mantenha um processo web. Mais de um scheduler é seguro, mas desnecessário.
