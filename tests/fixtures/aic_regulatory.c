#include <assert.h>
#include <stdbool.h>
#include <string.h>

#define CONFIG_AIC_POWER_RESET
#define READ_ONCE(value) (value)

enum { BUS_DOWN_ST, BUS_UP_ST, BUS_HOLD_ST };
enum {
	PRODUCT_ID_AIC8801, PRODUCT_ID_AIC8800DC, PRODUCT_ID_AIC8800DW,
	PRODUCT_ID_AIC8800D80, PRODUCT_ID_AIC8800D80X2,
};

struct bus { int state; };
struct sdio_device { int chipid; struct bus *bus_if; };
struct mod_params { bool custregd; };
struct rwnx_hw {
	struct sdio_device *sdiodev;
	struct mod_params *mod_params;
	char reg_alpha2[3];
	int radar;
};
struct wiphy { struct rwnx_hw *hw; };
struct regulatory_request { char alpha2[2]; int dfs_region; };

static bool fw_wifi_power_on;
static int testmode, sends, transport_errors;
static char country_code[] = "00";
static char sent_country[3];

static struct rwnx_hw *wiphy_priv(struct wiphy *wiphy)
{
	return wiphy->hw;
}

static void rwnx_radar_set_domain(int *radar, int domain)
{
	*radar = domain;
}

static void rwnx_send_me_chan_config_req(struct rwnx_hw *hw, char *alpha2)
{
	assert(strlen(alpha2) == 2);
	memcpy(sent_country, alpha2, sizeof(sent_country));
	sends++;
	if (hw->sdiodev->bus_if->state != BUS_UP_ST)
		transport_errors++;
}

/* PRODUCTION_COUNTRY */
/* PRODUCTION_NOTIFIER */

static void set_country(struct wiphy *wiphy, const char *alpha2, int dfs_region)
{
	struct regulatory_request request = {
		.alpha2 = { alpha2[0], alpha2[1] },
		.dfs_region = dfs_region,
	};
	rwnx_reg_notifier(wiphy, &request);
}

int main(void)
{
	struct bus bus = { BUS_UP_ST };
	struct sdio_device sdio = { PRODUCT_ID_AIC8800D80X2, &bus };
	struct mod_params params = {};
	struct rwnx_hw hw = { .sdiodev = &sdio, .mod_params = &params };
	struct rwnx_hw *rwnx_hw = &hw;
	struct wiphy wiphy = { &hw };

	assert(!strcmp(rwnx_reg_country(&hw), "00"));
	fw_wifi_power_on = true;
	set_country(&wiphy, "CN", 0);
	assert(sends == 1 && !strcmp(sent_country, "CN"));

	fw_wifi_power_on = false;
	bus.state = BUS_HOLD_ST;
	set_country(&wiphy, "US", 1);
	assert(hw.radar == 1);
	set_country(&wiphy, "DE", 2);
	assert(hw.radar == 2 && sends == 1);

	fw_wifi_power_on = true;
	bus.state = BUS_UP_ST;
	/* PRODUCTION_REPLAY */
	assert(transport_errors == 0 && sends == 2 && !strcmp(sent_country, "DE"));

	bus.state = BUS_HOLD_ST;
	set_country(&wiphy, "JP", 3);
	assert(transport_errors == 1 && !strcmp(sent_country, "JP"));
	fw_wifi_power_on = false;
	bus.state = BUS_DOWN_ST;
	set_country(&wiphy, "00", 0);
	assert(transport_errors == 2 && !strcmp(sent_country, "00"));

	hw.reg_alpha2[0] = '\0';
	params.custregd = true;
	memcpy(country_code, "US", sizeof(country_code));
	bus.state = BUS_UP_ST;
	set_country(&wiphy, "CA", 1);
	assert(!strcmp(sent_country, "CA") && !strcmp(rwnx_reg_country(&hw), "US"));
	return 0;
}
