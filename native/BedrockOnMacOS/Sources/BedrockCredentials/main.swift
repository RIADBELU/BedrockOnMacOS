import Foundation
import Security
import LocalAuthentication

// JSON travels only over private stdin/stdout pipes, never process arguments.
// Keychain service is separate from Xodus Store credentials.
struct Request: Decodable { let action: String; let account: String; let value: String? }
func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}
func query(_ account: String) -> [String: Any] {
    [kSecClass as String: kSecClassGenericPassword,
     kSecAttrService as String: "BedrockOnMacOS Xbox",
     kSecAttrAccount as String: account,
     kSecAttrSynchronizable as String: false]
}
let data = FileHandle.standardInput.readDataToEndOfFile()
guard data.count < 65536, let request = try? JSONDecoder().decode(Request.self, from: data)
else { fail("Invalid credential request.") }
if request.action == "store-status" || request.action == "store-delete" {
    guard request.account == "default" || (UUID(uuidString: request.account)?.uuidString.lowercased() == request.account) else { fail("Invalid Store namespace.") }
    let service = request.account == "default" ? "Xodus Service" : "Xodus Service / BedrockOnMacOS / " + request.account
    // Reset removes only this namespace's Store credentials; game data lives on disk.
    if request.action == "store-delete" {
        for name in ["user-DA", "user-tokens"] {
            let item: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: name]
            let status = SecItemDelete(item as CFDictionary)
            guard status == errSecSuccess || status == errSecItemNotFound else { fail("Keychain delete failed (\(status)).") }
        }
        print("{}")
        exit(0)
    }
    let context = LAContext()
    context.interactionNotAllowed = true
    var saved = true
    var available = true
    for name in ["user-DA", "user-tokens"] {
        let probe: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service, kSecAttrAccount as String: name, kSecReturnAttributes as String: true, kSecMatchLimit as String: kSecMatchLimitOne, kSecUseAuthenticationContext as String: context]
        let status = SecItemCopyMatching(probe as CFDictionary, nil)
        if status != errSecSuccess { saved = false }
        if status != errSecSuccess && status != errSecItemNotFound { available = false }
    }
    let output = try! JSONSerialization.data(withJSONObject: ["saved": saved, "available": available])
    FileHandle.standardOutput.write(output)
    exit(0)
}
// The player's Nexus Mods personal API key (Minecraft Dungeons II mods, scripts/launcher_nexus.py): one item,
// read only for a download the player starts, never written to disk or logs.
if request.action.hasPrefix("nexus-") {
    guard request.account == "personal" else { fail("Invalid credential request.") }
    var item: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                               kSecAttrService as String: "Blockintosh Nexus Mods",
                               kSecAttrAccount as String: "personal-api-key",
                               kSecAttrSynchronizable as String: false]
    switch request.action {
    case "nexus-read":
        item[kSecReturnData as String] = true
        item[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(item as CFDictionary, &result)
        if status == errSecItemNotFound { print("null"); exit(0) }
        guard status == errSecSuccess, let secret = result as? Data,
              let value = String(data: secret, encoding: .utf8) else { fail("Keychain read failed (\(status)).") }
        FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: ["value": value]))
    case "nexus-write":
        // Nexus keys are long base64-like strings; anything else is a paste mistake
        guard let value = request.value?.trimmingCharacters(in: .whitespacesAndNewlines), (16..<4096).contains(value.utf8.count),
              value.range(of: "^[A-Za-z0-9+/=_.-]+$", options: .regularExpression) != nil else { fail("Invalid API key.") }
        var status = SecItemUpdate(item as CFDictionary, [kSecValueData as String: Data(value.utf8)] as CFDictionary)
        if status == errSecItemNotFound {
            item[kSecValueData as String] = Data(value.utf8)
            item[kSecAttrLabel as String] = "Blockintosh Nexus Mods API key"
            item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            status = SecItemAdd(item as CFDictionary, nil)
        }
        guard status == errSecSuccess else { fail("Keychain save failed (\(status)).") }
        print("{}")
    case "nexus-delete":
        let status = SecItemDelete(item as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { fail("Keychain delete failed (\(status)).") }
        print("{}")
    default: fail("Invalid credential action.")
    }
    exit(0)
}
// Java Edition sign-ins (scripts/launcher_java_auth.py): the Microsoft refresh token of the official launcher's
// client, one item per Java account; the Minecraft token a launch uses is minted again and never saved.
if request.action.hasPrefix("java-") {
    guard request.account.range(of: "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}@[0-9a-f]{16}$", options: .regularExpression) != nil
    else { fail("Invalid credential request.") }
    var item: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                               kSecAttrService as String: "Blockintosh Java Edition",
                               kSecAttrAccount as String: request.account,
                               kSecAttrSynchronizable as String: false]
    switch request.action {
    case "java-read":
        item[kSecReturnData as String] = true
        item[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(item as CFDictionary, &result)
        if status == errSecItemNotFound { print("null"); exit(0) }
        guard status == errSecSuccess, let secret = result as? Data,
              let value = String(data: secret, encoding: .utf8) else { fail("Keychain read failed (\(status)).") }
        FileHandle.standardOutput.write(try! JSONSerialization.data(withJSONObject: ["value": value]))
    case "java-write":
        guard let value = request.value, !value.isEmpty, value.utf8.count < 32768, !value.contains("\0")
        else { fail("Invalid credential value.") }
        var status = SecItemUpdate(item as CFDictionary, [kSecValueData as String: Data(value.utf8)] as CFDictionary)
        if status == errSecItemNotFound {
            item[kSecValueData as String] = Data(value.utf8)
            item[kSecAttrLabel as String] = "Blockintosh Java Edition account"
            item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
            status = SecItemAdd(item as CFDictionary, nil)
        }
        guard status == errSecSuccess else { fail("Keychain save failed (\(status)).") }
        print("{}")
    case "java-delete":
        let status = SecItemDelete(item as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else { fail("Keychain delete failed (\(status)).") }
        print("{}")
    default: fail("Invalid credential action.")
    }
    exit(0)
}
guard request.account.range(of: "^(default|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})@[0-9a-f]{16}$", options: .regularExpression) != nil
else { fail("Invalid credential request.") }
var item = query(request.account)
switch request.action {
case "read":
    item[kSecReturnData as String] = true
    item[kSecMatchLimit as String] = kSecMatchLimitOne
    var result: CFTypeRef?
    let status = SecItemCopyMatching(item as CFDictionary, &result)
    if status == errSecItemNotFound { print("null"); exit(0) }
    guard status == errSecSuccess, let secret = result as? Data,
          let value = String(data: secret, encoding: .utf8) else { fail("Keychain read failed (\(status)).") }
    let output = try! JSONSerialization.data(withJSONObject: ["value": value])
    FileHandle.standardOutput.write(output)
case "write":
    guard let value = request.value, !value.isEmpty, value.utf8.count < 32768,
          !value.contains("\0") else { fail("Invalid credential value.") }
    let attributes = [kSecValueData as String: Data(value.utf8)]
    var status = SecItemUpdate(item as CFDictionary, attributes as CFDictionary)
    if status == errSecItemNotFound {
        item[kSecValueData as String] = Data(value.utf8)
        item[kSecAttrLabel as String] = "BedrockOnMacOS Xbox account"
        item[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        status = SecItemAdd(item as CFDictionary, nil)
    }
    guard status == errSecSuccess else { fail("Keychain save failed (\(status)).") }
    print("{}")
case "delete":
    let status = SecItemDelete(item as CFDictionary)
    guard status == errSecSuccess || status == errSecItemNotFound else { fail("Keychain delete failed (\(status)).") }
    print("{}")
default: fail("Invalid credential action.")
}
