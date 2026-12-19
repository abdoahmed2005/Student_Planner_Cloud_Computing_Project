# StudyHub --- EC2 Deployment & Testing Commands

This document is a command reference for the StudyHub cloud deployment
on **Amazon Linux 2023**, using **Docker Compose**, **PostgreSQL**,
**Nginx**, **Let's Encrypt**, and **Amazon S3**.

## Environment reference

  Item                    Value
  ----------------------- -------------------------
  EC2 working directory   `/opt/studyhub`
  AWS Region              `us-east-1`
  EC2 operating system    Amazon Linux 2023
  Application domain      `studyhubs.duckdns.org`
  Elastic IP              `44.196.208.78`
  PostgreSQL container    `studyhub-db-1`
  Application container   `studyhub-app-1`
  S3 bucket               `studyhub-materials-1`
  EBS data mount          `/mnt/studyhub-data`

> **Important:** Run commands in the appropriate environment. Commands
> marked **EC2** belong in the EC2 SSH terminal. Commands marked
> **PostgreSQL** belong inside the PostgreSQL prompt. The SCP example
> belongs in Windows PowerShell.
>
> This is a reconstructed command reference, not a complete raw terminal
> transcript. Some original manual installation/download commands were
> not retained, so they are not guessed here. Review commands before
> running them.

------------------------------------------------------------------------

## 1. System and Docker

**EC2 --- install and start Docker** (installation commands; do not
rerun unnecessarily):

``` bash
sudo dnf update -y
sudo dnf install -y docker
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user
```

After adding the user to the Docker group, reconnect to EC2 for the new
group membership to take effect. Using `sudo docker` remains an option.

**Check Docker:**

``` bash
docker --version
docker info
docker ps
docker ps -a
```

## 2. Docker Compose and Buildx

``` bash
docker compose version
docker buildx version
docker buildx ls
docker buildx inspect
```

These commands check Compose and Buildx versions and builder
configuration. Compose and Buildx were manually installed during setup;
the exact original download commands are not available in the retained
command history.

## 3. EBS storage

**Inspect disks and mounts:**

``` bash
lsblk
df -h
sudo file -s /dev/nvme1n1
sudo blkid /dev/nvme1n1
findmnt /mnt/studyhub-data
```

**Mount configuration and PostgreSQL directory:**

``` bash
sudo nano /etc/fstab
sudo mount -a
sudo mkdir -p /mnt/studyhub-data/postgres
sudo chown -R 70:70 /mnt/studyhub-data/postgres
ls -ld /mnt/studyhub-data/postgres
```

The configured `/etc/fstab` entry is:

``` text
UUID=cc947631-448c-4726-b598-1840dfe565ef /mnt/studyhub-data ext4 defaults,nofail 0 2
```

**Destructive command --- do not run against the existing data volume:**

``` bash
sudo mkfs -t ext4 /dev/nvme1n1
```

`mkfs` formats the disk and can destroy existing PostgreSQL data. It is
included for reference only, not as a routine test.

## 4. Project files and permissions

``` bash
sudo mkdir -p /opt/studyhub
sudo chown -R ec2-user:ec2-user /opt/studyhub
cd /opt/studyhub
ls -la
ls -la deploy
ls -la deploy/nginx
```

**Example Windows PowerShell archive transfer:**

``` powershell
scp -i studyhub-key.pem studyhub-deploy.tar.gz ec2-user@44.196.208.78:/tmp/
```

The key filename and archive location must match the files on your own
computer.

**Example archive extraction** (only if the archive is present at that
path):

``` bash
sudo tar -xzf /tmp/studyhub-deploy.tar.gz -C /opt/studyhub
```

**Permissions:**

``` bash
sudo find /opt/studyhub -type d -exec chmod 755 {} \;
sudo find /opt/studyhub -type f -exec chmod 644 {} \;
sudo chmod 755 /opt/studyhub/docker-entrypoint.sh
sudo chmod 600 /opt/studyhub/.env
```

The `.env` file contains secrets. Do not display it or share its
contents.

## 5. Docker Compose deployment

Run these commands from `/opt/studyhub`.

**Validate the production Compose configuration:**

``` bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml config -q
```

**Build and start the services:**

``` bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d --build
```

**Start without forcing a rebuild:**

``` bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d
```

**Inspect services and logs:**

``` bash
sudo docker compose ps
sudo docker ps -a
sudo docker compose logs -f app
sudo docker compose logs -f db
sudo docker compose logs --tail=50
```

**Restart services:**

``` bash
sudo docker compose restart
```

**Open a shell inside the application container:**

``` bash
sudo docker compose exec app sh
```

> Avoid `docker compose down -v` unless you deliberately intend to
> remove Compose-managed volumes. It can delete persistent data stored
> in Docker volumes.

## 6. Nginx

``` bash
sudo dnf install -y nginx
sudo systemctl enable --now nginx
sudo nano /etc/nginx/nginx.conf
sudo nano /etc/nginx/sites-available/studyhub.conf
sudo ls -la /etc/nginx/conf.d/
sudo cat /etc/nginx/nginx.conf
sudo nginx -t
sudo systemctl reload nginx
sudo systemctl status nginx
```

`nginx -t` checks configuration syntax. Reload Nginx after a successful
test.

## 7. Domain, HTTPS, and certificate renewal

**Install Certbot and its Nginx integration:**

``` bash
sudo dnf install -y certbot python3-certbot-nginx
```

**Request/install the certificate:**

``` bash
sudo certbot --nginx -d studyhubs.duckdns.org
```

**Test renewal:**

``` bash
sudo certbot renew --dry-run
```

**Test the website and health endpoint:**

``` bash
curl -I http://studyhubs.duckdns.org
curl -I https://studyhubs.duckdns.org
curl -i https://studyhubs.duckdns.org/healthz
curl -fsS http://127.0.0.1:8000/healthz
```

Expected health response:

``` json
{"status":"ok"}
```

## 8. AWS identity and S3

The EC2 instance uses its attached IAM role for AWS access. Do not put
static AWS access keys in the application `.env` when using this role.

**Check the AWS identity and bucket access:**

``` bash
aws sts get-caller-identity
aws s3api head-bucket --bucket studyhub-materials-1
aws s3 ls s3://studyhub-materials-1/
```

**Create a temporary test file:**

``` bash
echo "StudyHub S3 integration test" > /tmp/studyhub-s3-test.txt
```

**Upload, download, compare, and remove the test object:**

``` bash
aws s3 cp /tmp/studyhub-s3-test.txt s3://studyhub-materials-1/diagnostics/studyhub-s3-test.txt
aws s3 cp s3://studyhub-materials-1/diagnostics/studyhub-s3-test.txt /tmp/studyhub-s3-downloaded.txt
diff /tmp/studyhub-s3-test.txt /tmp/studyhub-s3-downloaded.txt
aws s3 rm s3://studyhub-materials-1/diagnostics/studyhub-s3-test.txt
```

No output from `diff` means the files match. The final command deletes
the test object; use it only for the temporary diagnostic object shown
above.

## 9. Email and reminders

**Check SMTP configuration:**

``` bash
sudo docker compose exec app flask --app app check-mail
```

**Send a test email** (replace the placeholder with your own recipient
address):

``` bash
sudo docker compose exec app flask --app app send-test-email YOUR_EMAIL
```

**Dry-run due-task reminders without sending notifications:**

``` bash
sudo docker compose exec app flask --app app notify-due-tasks --dry-run
```

## 10. Google OAuth investigation

**Search the application source for OAuth configuration and callback
references:**

``` bash
grep -RniE 'redirect_uri|google.*callback|callback.*google|GOOGLE_CLIENT' app/
```

**Edit environment configuration and protect it:**

``` bash
nano .env
chmod 600 .env
```

The redirect URI identified from the application's callback
configuration is:

``` text
https://studyhubs.duckdns.org/auth/oauth/google/callback
```

The authorized JavaScript origin is:

``` text
https://studyhubs.duckdns.org
```

Configure these in the Google Cloud OAuth client. Never paste the Google
Client Secret into chat, screenshots, or shared logs.

## 11. PostgreSQL database inspection

**EC2 --- connect to PostgreSQL:**

``` bash
sudo docker exec -it studyhub-db-1 sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
```

The following commands are run **inside the PostgreSQL prompt**, not in
the normal EC2 shell:

  -----------------------------------------------------------------------
  PostgreSQL command                  Purpose
  ----------------------------------- -----------------------------------
  `\\l`                               List databases

  `\\c database_name`                 Connect to a database

  `\\dt`                              List tables in the current schema

  `\\dt *.*`                          List tables across schemas

  `\\d table_name`                    Show a table's structure

  `\\du`                              List database roles/users

  `SELECT current_database();`        Show the current database

  `SELECT * FROM users LIMIT 10;`     Show up to 10 rows, if a `users`
                                      table exists

  `SELECT COUNT(*) FROM users;`       Count rows in the `users` table, if
                                      it exists

  `\\q`                               Exit PostgreSQL
  -----------------------------------------------------------------------

Use the actual table names returned by `\\dt`; `users` is only an
example.

------------------------------------------------------------------------

## 12. Quick post-restart health check

After stopping and starting the EC2 instance, run these checks in order.

``` bash
# Check Docker
sudo systemctl status docker --no-pager

# Check the EBS data volume
findmnt /mnt/studyhub-data
df -h

# Go to the project directory
cd /opt/studyhub

# Validate Compose configuration
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml config -q

# Check containers and health
sudo docker ps -a
sudo docker compose ps

# Inspect recent application and database logs
sudo docker compose logs --tail=50 app
sudo docker compose logs --tail=50 db

# Check Nginx
sudo nginx -t
sudo systemctl status nginx --no-pager

# Check public HTTPS health
curl -i https://studyhubs.duckdns.org/healthz

# Check AWS role and S3 access
aws sts get-caller-identity
aws s3 ls s3://studyhub-materials-1/
```

A successful application health check should return HTTP `200` and:

``` json
{"status":"ok"}
```

If containers are stopped, start them from `/opt/studyhub`:

``` bash
sudo docker compose -f compose.yaml -f deploy/compose.prod.yaml up -d
```

## 13. Safety reminders

-   Do not run `mkfs` on the existing EBS data volume.
-   Do not terminate the EC2 instance if you intend to keep it.
-   Do not release the Elastic IP.
-   Do not delete the S3 bucket or IAM role.
-   Do not share `.env`, database passwords, Google Client Secrets, or
    private keys.
-   Do not publish PostgreSQL port `5432` or Gunicorn port `8000` to the
    public internet.
-   Stopping EC2 stops the containers; verify their status after
    restarting.
-   Keep the additional EBS volume attached and mounted at
    `/mnt/studyhub-data`.
