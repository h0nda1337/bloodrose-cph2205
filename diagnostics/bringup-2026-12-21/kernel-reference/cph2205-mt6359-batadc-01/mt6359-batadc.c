// SPDX-License-Identifier: GPL-2.0-only
/* Direct battery ADC channel of the MT6359 PMIC on the Oppo CPH2205. */
#include <linux/delay.h>
#include <linux/iio/iio.h>
#include <linux/mfd/mt6397/core.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <linux/regmap.h>

#include "mt6359-batadc-sample.h"

struct mt6359_batadc {
	struct regmap *map;
	struct mutex lock;
};

static const struct iio_chan_spec mt6359_batadc_channel = {
	.type = IIO_VOLTAGE,
	.indexed = 1,
	.channel = 0,
	.datasheet_name = "BATADC",
	.info_mask_separate = BIT(IIO_CHAN_INFO_RAW) |
			      BIT(IIO_CHAN_INFO_SCALE) |
			      BIT(IIO_CHAN_INFO_PROCESSED),
};

static int mt6359_batadc_read_raw(struct iio_dev *indio_dev,
				  const struct iio_chan_spec *chan,
				  int *val, int *val2, long mask)
{
	struct mt6359_batadc *adc = iio_priv(indio_dev);
	unsigned int raw;
	int ret;

	if (mask == IIO_CHAN_INFO_SCALE) {
		*val = MT6359_BATADC_FULL_SCALE_MV;
		*val2 = 15;
		return IIO_VAL_FRACTIONAL_LOG2;
	}
	if (mask != IIO_CHAN_INFO_RAW && mask != IIO_CHAN_INFO_PROCESSED)
		return -EINVAL;

	mutex_lock(&adc->lock);
	ret = mt6359_batadc_sample(adc->map, &raw);
	mutex_unlock(&adc->lock);
	if (ret)
		return ret;

	if (mask == IIO_CHAN_INFO_PROCESSED) {
		ret = mt6359_batadc_mv(raw, val);
		if (ret)
			return ret;
	} else {
		*val = raw;
	}
	return IIO_VAL_INT;
}

static const struct iio_info mt6359_batadc_info = {
	.read_raw = mt6359_batadc_read_raw,
};

static int mt6359_batadc_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct mt6397_chip *pmic = dev_get_drvdata(dev->parent);
	struct device_node *bat;
	struct mt6359_batadc *adc;
	struct iio_dev *indio_dev;
	u32 channel, ratio[2], samples;
	bool matches;

	if (!pmic || pmic->chip_id != MT6359_CHIP_ID || !pmic->regmap)
		return -ENODEV;

	bat = of_get_child_by_name(dev->of_node, "batadc");
	matches = bat && of_device_is_available(bat) &&
		  !of_property_read_u32(bat, "channel", &channel) && channel == 0 &&
		  of_property_count_u32_elems(bat, "resistance-ratio") == 2 &&
		  !of_property_read_u32_array(bat, "resistance-ratio", ratio, 2) &&
		  ratio[0] == 7 && ratio[1] == 2 &&
		  !of_property_read_u32(bat, "avg-num", &samples) && samples == 128;
	of_node_put(bat);
	if (!matches)
		return dev_err_probe(dev, -ENODEV, "Unsupported battery ADC channel description\n");

	indio_dev = devm_iio_device_alloc(dev, sizeof(*adc));
	if (!indio_dev)
		return -ENOMEM;
	adc = iio_priv(indio_dev);
	adc->map = pmic->regmap;
	mutex_init(&adc->lock);
	indio_dev->name = "mt6359-batadc";
	indio_dev->channels = &mt6359_batadc_channel;
	indio_dev->num_channels = 1;
	indio_dev->info = &mt6359_batadc_info;
	indio_dev->modes = INDIO_DIRECT_MODE;

	return devm_iio_device_register(dev, indio_dev);
}

static const struct of_device_id mt6359_batadc_of_match[] = {
	{ .compatible = "mediatek,mt6359-auxadc" },
	{ }
};
MODULE_DEVICE_TABLE(of, mt6359_batadc_of_match);

static struct platform_driver mt6359_batadc_driver = {
	.probe = mt6359_batadc_probe,
	.driver = {
		.name = "mt6359-batadc",
		.of_match_table = mt6359_batadc_of_match,
	},
};
module_platform_driver(mt6359_batadc_driver);

MODULE_DESCRIPTION("MT6359 direct battery ADC channel");
MODULE_LICENSE("GPL");
