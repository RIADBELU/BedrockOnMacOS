import Foundation
import Security
import LocalAuthentication

// This executable owns the experimental account vault. The Store engine never
// accesses Keychain. Requests and secrets travel through private stdin/stdout.
struct Vault: Codable {
    let version: Int
    var store: [String: String]?
    var xboxRefresh: String?
    var xuid: String?
}
// One Store device per Mac and data folder, shared by its accounts the way a
// Windows PC is one device for all of its users. Only device credentials.
struct DeviceVault: Codable {
    let version: Int
    let store: [String: String]
}
struct Header: Decodable {
    let action: String
    let account: String
}
struct Request: Decodable {
    let value: Vault?
}
struct DeviceRequest: Decodable {
    let value: DeviceVault?
}
let service = "dev.blockintosh.accounts.v1"
let deviceService = "dev.blockintosh.store-device.v1"
let limit = 1_048_576
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}
func output(_ value: Any) {
    guard let data = try? JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    else { fail("Account response could not be encoded.") }
    FileHandle.standardOutput.write(data)
}
func matches(_ value: String, _ pattern: String) -> Bool {
    value.range(of: pattern, options: .regularExpression) != nil
}
func validStore(_ store: [String: String], _ keys: Set<String>) -> Bool {
    guard Set(store.keys) == keys else { return false }
    for value in store.values {
        guard value.utf8.count <= 262144,
              let data = value.data(using: .utf8),
              (try? JSONSerialization.jsonObject(with: data)) is [String: Any]
        else { return false }
    }
    return true
}
func valid(_ vault: Vault) -> Bool {
    guard vault.version == 1 else { return false }
    if let store = vault.store,
       !validStore(store, ["dev_license", "device-tokens", "user-tokens", "user-DA"]) { return false }
    if let refresh = vault.xboxRefresh,
       refresh.isEmpty || refresh.utf8.count >= 32768 || refresh.contains("\0") { return false }
    if let xuid = vault.xuid, !matches(xuid, "^[0-9]{1,20}$") { return false }
    guard vault.store != nil || vault.xboxRefresh != nil else { return false }
    return true
}
func valid(_ device: DeviceVault) -> Bool {
    device.version == 1 && validStore(device.store, ["dev_license", "device-tokens"])
}
var data = Data()
while data.count <= limit {
    let chunk = FileHandle.standardInput.readData(ofLength: min(65536, limit + 1 - data.count))
    if chunk.isEmpty { break }
    data.append(chunk)
}
guard data.count <= limit,
      let request = try? JSONDecoder().decode(Header.self, from: data),
      matches(request.account, "^(default|device|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})@[0-9a-f]{16}$")
else { fail("Invalid account request.") }
let isDevice = request.account.hasPrefix("device@")
// The secret this request may write, validated for its kind; nil when invalid.
func requestedSecret() -> Data? {
    if isDevice {
        guard let device = (try? JSONDecoder().decode(DeviceRequest.self, from: data))?.value, valid(device)
        else { return nil }
        return try? JSONEncoder().encode(device)
    }
    guard let vault = (try? JSONDecoder().decode(Request.self, from: data))?.value, valid(vault)
    else { return nil }
    return try? JSONEncoder().encode(vault)
}
func validSecret(_ secret: Data) -> Bool {
    if isDevice { return (try? JSONDecoder().decode(DeviceVault.self, from: secret)).map(valid) ?? false }
    return (try? JSONDecoder().decode(Vault.self, from: secret)).map(valid) ?? false
}
var query: [String: Any] = [
    kSecClass as String: kSecClassGenericPassword,
    kSecAttrService as String: isDevice ? deviceService : service,
    kSecAttrAccount as String: request.account,
    kSecAttrSynchronizable as String: false
]
switch request.action {
case "validate":
    // Pure validation used by build checks; this path never touches Keychain.
    guard requestedSecret() != nil else { fail("Invalid account credentials.") }
    output(["valid": true])
case "status":
    let context = LAContext()
    context.interactionNotAllowed = true
    query[kSecUseAuthenticationContext as String] = context
    query[kSecMatchLimit as String] = kSecMatchLimitOne
    query[kSecReturnData as String] = true
    var result: CFTypeRef?
    let status = SecItemCopyMatching(query as CFDictionary, &result)
    if status == errSecItemNotFound {
        output(["saved": false, "available": true])
    } else if status == errSecSuccess, let secret = result as? Data,
              let value = try? JSONDecoder().decode(Vault.self, from: secret), valid(value) {
        output(["saved": value.store != nil, "available": true])
    } else {
        output(["saved": false, "available": false])
    }
case "read":
    query[kSecReturnData as String] = true
    query[kSecMatchLimit as String] = kSecMatchLimitOne
    var result: CFTypeRef?
    let status = SecItemCopyMatching(query as CFDictionary, &result)
    if status == errSecItemNotFound { output(["value": NSNull()]); exit(0) }
    guard status == errSecSuccess, let secret = result as? Data,
          secret.count <= limit, validSecret(secret),
          let object = try? JSONSerialization.jsonObject(with: secret)
    else { fail("Account credentials could not be read.") }
    output(["value": object])
case "write":
    guard let secret = requestedSecret(), secret.count <= limit
    else { fail("Invalid account credentials.") }
    let attributes: [String: Any] = [kSecValueData as String: secret]
    var status = SecItemUpdate(query as CFDictionary, attributes as CFDictionary)
    if status == errSecItemNotFound {
        query[kSecValueData as String] = secret
        query[kSecAttrLabel as String] = isDevice ? "Blockintosh Store device" : "Blockintosh Microsoft account"
        query[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        status = SecItemAdd(query as CFDictionary, nil)
    }
    guard status == errSecSuccess else { fail("Account credentials could not be saved.") }
    output([:])
case "delete":
    let status = SecItemDelete(query as CFDictionary)
    guard status == errSecSuccess || status == errSecItemNotFound
    else { fail("Account credentials could not be removed.") }
    output([:])
case "store-delete", "xbox-delete":
    query[kSecReturnData as String] = true
    query[kSecMatchLimit as String] = kSecMatchLimitOne
    var result: CFTypeRef?
    let status = SecItemCopyMatching(query as CFDictionary, &result)
    if status == errSecItemNotFound {
        output([:])
        exit(0)
    }
    guard status == errSecSuccess, let secret = result as? Data,
          var value = try? JSONDecoder().decode(Vault.self, from: secret), valid(value)
    else { fail("Account credentials could not be read.") }
    if request.action == "store-delete" { value.store = nil } else {
        value.xboxRefresh = nil
        value.xuid = nil
    }
    var updateQuery = query
    updateQuery.removeValue(forKey: kSecReturnData as String)
    updateQuery.removeValue(forKey: kSecMatchLimit as String)
    if value.store == nil && value.xboxRefresh == nil {
        let deleted = SecItemDelete(updateQuery as CFDictionary)
        guard deleted == errSecSuccess || deleted == errSecItemNotFound
        else { fail("Account credentials could not be removed.") }
    } else {
        guard let updated = try? JSONEncoder().encode(value) else { fail("Account credentials could not be encoded.") }
        let result = SecItemUpdate(updateQuery as CFDictionary, [kSecValueData as String: updated] as CFDictionary)
        guard result == errSecSuccess else { fail("Account credentials could not be updated.") }
    }
    output([:])
default:
    fail("Invalid account action.")
}
