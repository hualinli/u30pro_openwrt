// SPDX-License-Identifier: GPL-2.0-only
#include <linux/init.h>
#include <linux/kernel.h>
#include <linux/limits.h>
#include <linux/of.h>
#include <asm/byteorder.h>

static const char *const shell_paths[] __initconst = {
	"/frame-sensor", "/front-sensor", "/back-sensor", "/bkchg-sensor",
};

/*
 * The stock calculation weights missing inputs. Use the board NTC directly,
 * as the stock driver does on fallback, with a single unfiltered sample.
 */
static char board_sensor[] = "board-thmzone";
static __be32 unity = cpu_to_be32(10000);
static __be32 zero;
static __be32 unclipped = cpu_to_be32(INT_MAX);

static const struct property board_model[] __initconst = {
	{ .name = "sensor-names", .length = sizeof(board_sensor), .value = board_sensor },
	{ .name = "temp-coeff", .length = sizeof(unity), .value = &unity },
	{ .name = "coeff-offset", .length = sizeof(zero), .value = &zero },
	{ .name = "temp-const", .length = sizeof(zero), .value = &zero },
	{ .name = "const-offset", .length = sizeof(zero), .value = &zero },
	{ .name = "temp-diff", .length = sizeof(unclipped), .value = &unclipped },
	{ .name = "virt-temp-diff", .length = sizeof(zero), .value = &zero },
};

/* OF retains each property for the lifetime of the live tree. */
static struct property replacements[ARRAY_SIZE(shell_paths)][ARRAY_SIZE(board_model)];

static bool __init stock_shell_node(struct device_node *node)
{
	return node && of_device_is_available(node) &&
	       of_device_is_compatible(node, "sprd,shell-thermal") &&
	       of_property_count_strings(node, "sensor-names") == 7 &&
	       of_property_match_string(node, "sensor-names", "wcn-thmzone") == 0 &&
	       of_property_match_string(node, "sensor-names", "usb-thmzone") == 1 &&
	       of_property_match_string(node, "sensor-names", board_sensor) == 5;
}

static int __init f50pro_shell_thermal_dt(void)
{
	struct device_node *nodes[ARRAY_SIZE(shell_paths)] = {};
	struct device_node *board_zone;
	unsigned int i, j;
	bool valid_board;

	if (!of_machine_is_compatible("sprd,ums9632"))
		return 0;

	board_zone = of_find_node_by_path("/thermal-zones/board-thmzone");
	valid_board = board_zone && of_device_is_available(board_zone) &&
		      of_property_present(board_zone, "thermal-sensors");
	of_node_put(board_zone);
	if (!valid_board) {
		pr_warn("F50 Pro shell thermal: board temperature zone unavailable\n");
		return 0;
	}

	/* Check all four nodes before changing any of them. */
	for (i = 0; i < ARRAY_SIZE(shell_paths); i++) {
		nodes[i] = of_find_node_by_path(shell_paths[i]);
		if (!stock_shell_node(nodes[i])) {
			pr_warn("F50 Pro shell thermal: unexpected node %s\n", shell_paths[i]);
			goto out;
		}
	}

	for (i = 0; i < ARRAY_SIZE(shell_paths); i++) {
		for (j = 0; j < ARRAY_SIZE(board_model); j++) {
			struct property *prop = &replacements[i][j];

			*prop = board_model[j];
			of_update_property(nodes[i], prop);
		}
	}
	pr_info("F50 Pro shell thermal: four zones use the board NTC\n");

out:
	for (i = 0; i < ARRAY_SIZE(nodes); i++)
		of_node_put(nodes[i]);
	return 0;
}
arch_initcall(f50pro_shell_thermal_dt);
