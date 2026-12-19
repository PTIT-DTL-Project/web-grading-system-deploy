Dưới đây là quy trình đầy đủ và chính xác nhất (đã loại bỏ các bước thừa và cập nhật giải pháp kubectl port-forward ổn định) để bạn lưu lại làm tài liệu chuẩn mỗi khi cần dựng mới hoặc khôi phục hệ thống trên InstaBox.

1. Cài đặt công cụ hệ thống và sửa độ phân giải localhost

Chạy cụm lệnh sau trên terminal của máy ảo InstaBox mới:
bash
# 1. Cài đặt nano, htop, curl
sudo apt update && sudo apt install -y nano htop curl

# 2. Cài đặt cloudflared
sudo rm -f /etc/apt/sources.list.d/cloudflared.list /usr/share/keyrings/cloudflare-main.gpg
sudo mkdir -p --mode=0755 /usr/share/keyrings
curl -fsSL https://cloudflare.com | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://cloudflare.com any main' | sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt update && sudo apt install -y cloudflared


# 3. Cài đặt Helm và trỏ biến môi trường KUBECONFIG
curl -fsSL https://githubusercontent.com | bash
echo 'export KUBECONFIG=/etc/rancher/k3s/k3s.yaml' >> ~/.bashrc
source ~/.bashrc

# 4. Cài đặt OpenCode (tùy chọn)
curl -fsSL https://opencode.ai | bash
source ~/.bashrc

# 5. Ép localhost dùng IPv4 (127.0.0.1) để tránh lỗi cloudflared gọi nhầm IPv6 [::1]

```bash
sudo sed -i '/^::1.*localhost/d' /etc/hosts
grep -q "127.0.0.1 localhost" /etc/hosts || echo "127.0.0.1 localhost" | sudo tee -a /etc/hosts
sudo sysctl -w net.ipv6.conf.lo.disable_ipv6=1
```

2. Cài đặt K3s lưu dữ liệu trên phân vùng /data (20 GiB)

Cấu hình K3s lưu toàn bộ container image và Persistent Volume sang /data ngay từ đầu để không bao giờ bị lỗi đầy ổ gốc / (disk-pressure):
bash
# 1. Tạo cấu hình trỏ K3s sang /data
```bash
sudo mkdir -p /etc/rancher/k3s /data/k3s /data/k3s-storage
cat <<EOF | sudo tee /etc/rancher/k3s/config.yaml
data-dir: "/data/k3s"
default-local-storage-path: "/data/k3s-storage"
write-kubeconfig-mode: "644"
EOF
```
# 2. Cài đặt K3s
```bash
curl -sfL https://k3s.io | sh -
Use code with caution.
Đợi khoảng 30 giây và kiểm tra cụm đã sẵn sàng (STATUS: Ready):
bash
kubectl get nodes
```

3. Mở cổng localhost:30566 nối thẳng vào Traefik Ingress

Vì Firecracker microVM của InstaBox chặn mở trực tiếp cổng NodePort ra host, bạn dùng kubectl port-forward chạy ngầm kèm vòng lặp tự phục hồi để mở cố định cổng 30566 trên 127.0.0.1 (khớp hoàn toàn với máy deploy thứ 2):
```bash
nohup bash -c 'while true; do kubectl port-forward -n kube-system --address 127.0.0.1 svc/traefik 30566:80; sleep 2; done' > /data/traefik-pf.log 2>&1 &
```
Kiểm tra lại ngay (khi thấy trả về HTTP/1.1 404 Not Found là đã thông mạch):
```bash
sleep 2 && curl -I http://localhost:30566
```

4. Đẩy mã nguồn lên InstaBox và chạy hệ thống

1. Trên máy tính cá nhân của bạn: Tải thư mục dự án lên phân vùng /data/home của InstaBox:bash
instabox cp -r ./web-grading-system-deploy <ten-machine>:/data/home/
Use code with caution.
2. Trên terminal của InstaBox: Triển khai dự án và bật Cloudflare Tunnel chạy ngầm:bash
cd ~/web-grading-system-deploy

# Chạy lệnh deploy của dự án (Helm hoặc kubectl apply)
# helm install ... / kubectl apply -f ...

# Chạy ngầm Cloudflare Tunnel
```bash
nohup ./cloudflare_tunnel_run.sh > /dev/null 2>&1 &
```
```bash
nohup ./cloudflare_tunnel_run.sh > /data/tunnel.log 2>&1 &
```
Use code with caution.
• Cấu hình trên Cloudflare Zero Trust: Đặt tất cả các Public Hostname trỏ về http://localhost:30566. Khi cần chuyển đổi giữa 2 máy, bạn chỉ cần tắt cloudflared ở máy này và bật ở máy kia.

5. Các lệnh vận hành và bảo trì thường dùng

• Kiểm tra danh sách Pod và xem log:bash
kubectl get pods -n web-grading
kubectl logs -f -n web-grading <ten-pod>
Use code with caution.
• Dọn dẹp Pod lỗi cũ và image thừa sau vài lần cập nhật version mới (tránh đầy ổ /data):bash
kubectl delete pod --field-selector=status.phase=Failed -A
sudo k3s crictl rmi --prune
Use code with caution.
• Kiểm tra dung lượng ổ đĩa và RAM:bash
df -h / /data && free -h
Use code with caution.
Bạn có muốn tôi viết giúp một script tự động kiểm tra sức khỏe (healthcheck) để tự bật lại port-forward và cloudflared mỗi khi máy ảo InstaBox thức dậy sau chế độ ngủ đông (Idle Pause) không?


```bash
nohup ./cloudflare_tunnel_run.sh > /dev/null 2>&1 &
```

```bash
pgrep -a cloudflared
```

## Update .env

```bash
instabox push test1 .env.deploy.instabox /data/home/web-grading-system-deploy/.env
```

```bash
./deploy/setup-namespace.sh
```

```bash
NS=web-grading

kubectl -n $NS rollout restart deploy/keycloak \
  deploy/grading-course-service \
  deploy/grading-submission-service \
  deploy/grading-result-service \
  deploy/grading-executor-service \
  deploy/grading-ai-assistant-service
```

Xóa replicaset mà không sử dụng nữa : 
```bash
kubectl get rs -n web-grading -o jsonpath='{range .items[?(@.spec.replicas==0)]}{.metadata.name}{"\n"}{end}'
```


```bash
kubectl get rs -n web-grading -o jsonpath='{range .items[?(@.spec.replicas==0)]}{.metadata.name}{"\n"}{end}' | xargs -r kubectl delete rs -n web-grading
```
