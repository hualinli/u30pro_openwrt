include $(TOPDIR)/rules.mk

PKG_NAME:=luci-app-f50pro-voice
PKG_VERSION:=0.1.0
PKG_RELEASE:=1
PKG_LICENSE:=MIT

include $(INCLUDE_DIR)/package.mk

define Package/luci-app-f50pro-voice
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=3. Applications
  TITLE:=F50 Pro cellular voice gateway
  DEPENDS:=+luci-base +python3 +alsa-utils +asterisk-pjsip +asterisk-res-agi \
    +asterisk-app-audiosocket +asterisk-res-clioriginate +asterisk-res-rtp-asterisk \
    +asterisk-bridge-simple +asterisk-codec-ulaw +cgi-io
  PKGARCH:=all
endef

define Build/Compile
endef

define Package/luci-app-f50pro-voice/conffiles
/etc/config/f50pro_voice
endef

define Package/luci-app-f50pro-voice/install
	$(CP) ./root/. $(1)/
	$(INSTALL_DIR) $(1)/www
	$(CP) ./htdocs/. $(1)/www/
endef

$(eval $(call BuildPackage,luci-app-f50pro-voice))
