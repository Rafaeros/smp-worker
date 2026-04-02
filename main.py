import serial
import serial.tools.list_ports
import requests
import time
import json

# Configuration
BAUD_RATE = 115200
API_BASE_URL = 'http://localhost:8080/api/v1'
ENDPOINT_LOG = f'{API_BASE_URL}/logs/device'
ENDPOINT_ORDER = f'{API_BASE_URL}/orders/device'

def auto_discover_gateway():
    print("\n🔍 Buscando Gateway SMP nas portas USB...")
    
    while True:
        ports = serial.tools.list_ports.comports()
        
        for port in ports:
            # Skip default Windows Bluetooth ports to avoid timeouts
            if "BTHENUM" in port.hwid: 
                continue

            try:
                with serial.Serial(port.device, BAUD_RATE, timeout=2) as ser:
                    time.sleep(1.5) # Wait for ESP32 to reboot after opening the serial port
                    
                    # Clear the ESP32 initialization buffer
                    ser.reset_input_buffer() 
                    
                    # Identify the Gateway
                    ser.write(b"DISCOVER_GATEWAY\n")
                    
                    response = ser.readline().decode('utf-8', errors='ignore').strip()
                    
                    if "GATEWAY_READY" in response or "Gateway Iniciado" in response:
                        print(f"✅ Gateway encontrado com sucesso na porta {port.device}!\n")
                        return port.device
            except Exception:
                pass # Ignore busy ports or non-target devices
                
        time.sleep(2) # Wait before rescanning all ports

def start_worker():
    print(f"🌐 Worker Inicializado. Apontando para API: {API_BASE_URL}")
    
    while True: # Infinite reconnection loop
        # 1. Auto-discover the correct COM port
        gateway_port = auto_discover_gateway()
        gateway = None
        
        try:
            # 2. Establish serial connection
            gateway = serial.Serial(gateway_port, BAUD_RATE, timeout=1)
            
            # 3. Main radio reading loop
            while True:
                if gateway.in_waiting > 0:
                    line = gateway.readline().decode('utf-8', errors='ignore').strip()
                    if not line or line.startswith("->") or line.startswith("📡"): 
                        continue 

                    print(f"\n📥 Rádio: {line}")

                    # ----------------------------------------------------
                    # 1. PROCESS PRODUCTION LOGS
                    # ----------------------------------------------------
                    if line.startswith("[LOG]"):
                        json_str = line.replace("[LOG]", "").strip()
                        try:
                            payload = json.loads(json_str)
                            mac_address = payload.get("mac")
                            
                            print(f"⏳ Enviando Log para o Java (MAC: {mac_address})...")
                            response = requests.post(ENDPOINT_LOG, json=payload, timeout=5)
                            
                            if response.status_code in [200, 201]:
                                gateway.write(f"{mac_address}|OK_LOG\n".encode('utf-8'))
                                print("✅ Java salvou! Confirmação enviada pro ar.")
                            else:
                                print(f"⚠️ Erro na API Java: HTTP {response.status_code}")
                        except Exception as e:
                            print(f"❌ Erro ao enviar para o Java: {e}")

                    # ----------------------------------------------------
                    # 2. PROCESS PRODUCTION ORDER (PO) REQUESTS
                    # ----------------------------------------------------
                    elif "] GET_ORDER" in line:
                        mac_address = line.split("]")[0].replace("[", "").strip()
                        try:
                            print(f"🔍 Consultando Java para OP da máquina {mac_address}...")
                            url_busca = f"{ENDPOINT_ORDER}/{mac_address}/current"
                            response = requests.get(url_busca, timeout=5)
                            
                            if response.status_code == 200:
                                data = response.json()
                                if data.get("data"):
                                    order_id = data["data"]["id"]
                                    order_code = data["data"]["code"]
                                    resposta_op = f"{mac_address}|ORDER:{order_id}:{order_code}\n"
                                else:
                                    resposta_op = f"{mac_address}|NO_ORDER\n"
                                    
                                gateway.write(resposta_op.encode('utf-8'))
                                print(f"✅ Resposta atirada pro ar: {resposta_op.strip()}")
                            else:
                                print(f"⚠️ Erro ao consultar OP no Java: HTTP {response.status_code}")
                        except Exception as e:
                            print(f"❌ Erro de conexão com o Java: {e}")

                    # ----------------------------------------------------
                    # 3. PROCESS MACHINE STATUS CHANGES
                    # ----------------------------------------------------
                    elif "] STATUS:" in line:
                        mac_address = line.split("]")[0].replace("[", "").strip()
                        status_str = line.split("STATUS:")[1].strip()
                        try:
                            print(f"📡 Atualizando Frontend: Máquina {mac_address} agora está {status_str}")
                            url_status = f"{API_BASE_URL}/devices/{mac_address}/status"
                            requests.post(url_status, json={"status": status_str}, timeout=3)
                        except Exception as e:
                            print(f"❌ Erro ao atualizar status no Java: {e}")

                    # ----------------------------------------------------
                    # 4. PROCESS HEARTBEATS (PING) AND HANDSHAKES
                    # ----------------------------------------------------
                    elif "] PING" in line:
                        mac_address = line.split("]")[0].replace("[", "").strip()
                        try:
                            url_ping = f"{API_BASE_URL}/devices/{mac_address}/ping"
                            res = requests.post(url_ping, timeout=3)
                            
                            if res.status_code in [200, 201]:
                                comando_pong = f"{mac_address}|OK_PONG\n"
                                gateway.write(comando_pong.encode('utf-8'))
                        except Exception:
                            pass 

        except serial.SerialException as e:
            # Handle USB disconnection and trigger reconnection loop
            print(f"\n🔌 ALERTA: Conexão USB perdida! ({e})")
            print("Aguardando o Gateway ser reconectado...\n")
            if gateway and gateway.is_open:
                gateway.close()
            time.sleep(2)
            
        except KeyboardInterrupt:
            print("\n🛑 Worker desligado com sucesso pelo usuário.")
            if gateway and gateway.is_open:
                gateway.close()
            break

if __name__ == '__main__':
    start_worker()