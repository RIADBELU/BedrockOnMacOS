import SwiftUI

struct ArkeSettingChange: Decodable, Identifiable {
    let id: String
    let title: String
    let value: String
    let detail: String
    let symbol: String
}

struct ArkeSettingsNotice: Decodable, Identifiable {
    let id: String
    let backend: String
    let renderer: String
    /// The first setup notice stays pending until acknowledged.
    var updated: Bool? = nil
    let changes: [ArkeSettingChange]
}

struct ArkePreparation: Decodable {
    let detected: Bool
    let changes: [ArkeSettingChange]
    let notice: ArkeSettingsNotice?
}

struct ArkeSettingsPresentation: Identifiable {
    let notice: ArkeSettingsNotice
    let profileName: String
    var destination = "Minecraft"
    var id: String { notice.id }
}

struct ArkeSettingsWarningSheet: View {
    let profileName: String
    let finish: (Bool) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 16) {
                Image(systemName: "slider.horizontal.3")
                    .font(.system(size: 22, weight: .medium))
                    .foregroundStyle(LauncherTheme.mint)
                    .frame(width: 48, height: 48)
                    .background(LauncherTheme.brandSurface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(15, 4)))
                VStack(alignment: .leading, spacing: 8) {
                    Text("ARKE · GRAPHICS SETTINGS")
                        .font(.system(size: 9, weight: .heavy)).tracking(1.5)
                        .foregroundStyle(LauncherTheme.mint)
                    Text("Change Arke’s settings?")
                        .font(.system(size: 25, weight: .bold)).tracking(-0.7)
                    Text("The recommended settings help Arke’s shaders render correctly. Changing them may cause missing effects or broken visuals.")
                        .font(.system(size: 12)).foregroundStyle(LauncherTheme.muted)
                        .lineSpacing(4).fixedSize(horizontal: false, vertical: true)
                }
            }.padding(28)

            VStack(alignment: .leading, spacing: 17) {
                HStack(spacing: 8) {
                    Image(systemName: "square.stack.3d.up")
                        .foregroundStyle(LauncherTheme.mint)
                    Text(profileName).lineLimit(1).truncationMode(.middle)
                    Spacer(minLength: 0)
                    Text("THIS PROFILE ONLY")
                        .font(.system(size: 8, weight: .heavy)).tracking(0.8)
                        .foregroundStyle(LauncherTheme.muted)
                }.font(.system(size: 11, weight: .semibold))

                LauncherDivider()

                VStack(alignment: .leading, spacing: 14) {
                    settingRow("Ray tracing & DLSS", symbol: "sun.max")
                    settingRow("MetalFX upscaling & sharpening", symbol: "sparkles.tv")
                    settingRow("Metal 3 fallback", symbol: "square.3.layers.3d")
                }
            }
            .padding(20)
            .background(LauncherTheme.frame.opacity(0.45), in: RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)))
            .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)).strokeBorder(LauncherTheme.border))
            .padding(.horizontal, 28)

            HStack(alignment: .top, spacing: 9) {
                Image(systemName: "checkmark.circle")
                    .foregroundStyle(LauncherTheme.mint).padding(.top, 1)
                Text("Your choices will stay saved for future launches. We’ll only ask once for this profile after you continue.")
                    .foregroundStyle(LauncherTheme.muted)
                    .lineSpacing(4).fixedSize(horizontal: false, vertical: true)
            }
            .font(.system(size: 11))
            .padding(.horizontal, 30).padding(.top, 20)

            HStack(spacing: 12) {
                Button("CANCEL", role: .cancel) { finish(false) }
                    .buttonStyle(LauncherButtonStyle()).keyboardShortcut(.cancelAction)
                Spacer(minLength: 0)
                Button("CHANGE SETTINGS") { finish(true) }
                    .buttonStyle(MintButtonStyle()).keyboardShortcut(.defaultAction)
            }.padding(28)
        }
        .frame(width: 560)
        .foregroundStyle(LauncherTheme.text)
        .background(LauncherTheme.surface)
        .tint(LauncherTheme.mint)
        .interactiveDismissDisabled()
    }

    private func settingRow(_ title: String, symbol: String) -> some View {
        Label {
            Text(title).font(.system(size: 12, weight: .medium))
        } icon: {
            Image(systemName: symbol).font(.system(size: 15, weight: .medium))
                .foregroundStyle(LauncherTheme.mint).frame(width: 24)
        }
    }
}

struct ArkeSettingsSheet: View {
    let presentation: ArkeSettingsPresentation
    var saving = false
    var message: String? = nil
    let finish: (Bool) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 16) {
                Image(systemName: "sparkles.tv")
                    .font(.system(size: 22, weight: .medium))
                    .foregroundStyle(LauncherTheme.mint)
                    .frame(width: 48, height: 48)
                    .background(LauncherTheme.brandSurface, in: RoundedRectangle(cornerRadius: LauncherLook.radius(15, 4)))
                VStack(alignment: .leading, spacing: 8) {
                    Text("READY FOR ARKE").font(.system(size: 9, weight: .heavy)).tracking(1.5)
                        .foregroundStyle(LauncherTheme.mint)
                    Text("Arke settings updated.")
                        .font(.system(size: 25, weight: .bold)).tracking(-0.7)
                    Text(presentation.notice.updated == false
                         ? "We found Arke. The settings it needs to render correctly are already on."
                         : "We found Arke and applied its recommended settings once. Here’s what changed.")
                        .font(.system(size: 12)).foregroundStyle(LauncherTheme.muted)
                        .lineSpacing(4).fixedSize(horizontal: false, vertical: true)
                }
            }.padding(28)

            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    HStack(spacing: 7) {
                        Text(presentation.profileName).lineLimit(1).truncationMode(.middle)
                        Text("·").foregroundStyle(LauncherTheme.muted)
                        Text(presentation.notice.renderer)
                        Spacer(minLength: 0)
                        Text(presentation.notice.updated == false ? "READY" : "UPDATED").font(.system(size: 8, weight: .heavy)).tracking(0.8)
                            .foregroundStyle(LauncherTheme.mint)
                    }.font(.system(size: 11, weight: .semibold))
                    LauncherDivider()
                    ForEach(presentation.notice.changes) { change in
                        HStack(alignment: .top, spacing: 12) {
                            Image(systemName: change.symbol)
                                .font(.system(size: 16, weight: .medium)).foregroundStyle(LauncherTheme.mint)
                                .frame(width: 24, height: 25)
                            VStack(alignment: .leading, spacing: 6) {
                                HStack(spacing: 12) {
                                    Text(change.title).font(.system(size: 13, weight: .semibold))
                                    Spacer(minLength: 0)
                                    Text(change.value).font(.system(size: 10, weight: .semibold))
                                        .foregroundStyle(LauncherTheme.mint)
                                        .padding(.horizontal, 10).padding(.vertical, 4)
                                        .background(LauncherTheme.mint.opacity(0.09), in: RoundedRectangle(cornerRadius: LauncherLook.radius(LauncherLook.capsule, 3)))
                                }
                                Text(change.detail).font(.system(size: 11)).foregroundStyle(LauncherTheme.muted)
                                    .lineSpacing(4).fixedSize(horizontal: false, vertical: true)
                            }
                        }.accessibilityElement(children: .combine)
                    }
                }.padding(20)
            }.frame(maxHeight: 360)
                .background(LauncherTheme.frame.opacity(0.45), in: RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)))
                .overlay(RoundedRectangle(cornerRadius: LauncherLook.radius(20, 4)).strokeBorder(LauncherTheme.border))
                .padding(.horizontal, 28)

            VStack(alignment: .leading, spacing: 4) {
                Text("These changes are already saved for this profile. Back to Launcher cancels this launch and keeps the settings.")
                Text("You can change them in Settings → Runtime. Your choices will be kept on future launches.")
                if ["d3dmetal", "fex-d3dmetal"].contains(presentation.notice.backend) {
                    Text("Metal 4 doesn’t let Arke initialize properly.")
                }
            }
                .font(.system(size: 10)).foregroundStyle(LauncherTheme.muted).lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 30).padding(.top, 18)
            if let message {
                Text(message).font(.system(size: 11)).foregroundStyle(LauncherTheme.sand)
                    .padding(.horizontal, 28).padding(.top, 12)
            }
            HStack(spacing: 12) {
                Button("BACK TO LAUNCHER") { finish(false) }.buttonStyle(LauncherButtonStyle())
                    .keyboardShortcut(.cancelAction).disabled(saving)
                Spacer(minLength: 0)
                if saving {
                    LauncherLoadingButton(title: "SAVING", symbol: "checkmark")
                } else {
                    Button("CONTINUE TO " + presentation.destination.uppercased()) { finish(true) }
                        .buttonStyle(MintButtonStyle()).keyboardShortcut(.defaultAction)
                }
            }.padding(28)
        }
        .frame(width: 560)
        .foregroundStyle(LauncherTheme.text)
        .background(LauncherTheme.surface)
        .tint(LauncherTheme.mint)
        .interactiveDismissDisabled()
    }
}
