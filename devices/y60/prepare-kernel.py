#!/usr/bin/env python3
"""Prepare an independent Y60 view of the shared UMS9620 baseline.

Preserve the bootloader-selected original DT/DTBO. No donor battery, panel,
touch firmware, BSP image or M8 userspace audio-volume policy is installed.
"""
from pathlib import Path
import runpy

HERE=Path(__file__).resolve().parent


def fix_panel_probe(kernel):
    display = kernel / 'drivers/unisoc_platform/sprd_disp'
    dsi = display / 'sprd_dsi.c'
    panel = display / 'sprd_dsi_panel.c'
    # On Y60 the DPHY device can exist before it has published driver data.
    # Keep a missing device fatal, but retry once an existing supplier binds.
    old_phy = '''\tdsi->phy = dev_get_drvdata(dev);
\tif (!dsi->phy) {
\t\tDRM_ERROR("dsi attach phy failed\\n");
\t\treturn -EINVAL;
\t}'''
    new_phy = old_phy.replace('return -EINVAL;',
                              'put_device(dev);\n\t\treturn -EPROBE_DEFER;')
    # The failing probe already registered panel0, which would otherwise
    # collide with the next probe. Its allocation belongs to the parent devres.
    old_attach = '''\tret = mipi_dsi_attach(slave);
\tif (ret) {
\t\tDRM_ERROR("failed to attach dsi panel to host\\n");
\t\tdrm_panel_remove(&panel->base);
\t\treturn ret;
\t}'''
    new_attach = old_attach.replace('\t\treturn ret;',
                                    '\t\tdevice_unregister(&panel->dev);\n\t\treturn ret;')
    old_create = '''static int sprd_panel_device_create(struct device *parent,
\t\t\t\t    struct sprd_panel *panel)
{
\tpanel->dev.class = display_class;'''
    new_create = '''/* The panel storage is managed by the MIPI device's devres. */
static void sprd_panel_device_release(struct device *dev)
{
}

''' + old_create + '\n\tpanel->dev.release = sprd_panel_device_release;'

    dsi_source, panel_source = dsi.read_text(), panel.read_text()

    def replace(source, old, new, name):
        if new in source:
            return source
        if source.count(old) != 1:
            raise ValueError('Unexpected Y60 display source: ' + name)
        return source.replace(old, new, 1)

    dsi_fixed = replace(dsi_source, old_phy, new_phy, 'DPHY attach')
    panel_fixed = replace(panel_source, old_attach, new_attach, 'panel attach')
    panel_fixed = replace(panel_fixed, old_create, new_create, 'panel device creation')
    if dsi_fixed != dsi_source:
        dsi.write_text(dsi_fixed)
    if panel_fixed != panel_source:
        panel.write_text(panel_fixed)


def apply(kernel):
    kernel=Path(kernel)
    runpy.run_path(str(HERE.parent/'m8/prepare-kernel.py'))['apply'](
        kernel, recipient='y60', charger_adapter=runpy.run_path(str(HERE/'charger.py'))['apply'])
    runpy.run_path(str(HERE.parent/'common/display-clock.py'))['apply'](
        kernel, mux_width=4, div_width=4)
    runpy.run_path(str(HERE/'touch.py'))['apply'](kernel)
    runpy.run_path(str(HERE/'audio.py'))['apply'](kernel)
    # Shared Linux-DRM binding/lifetime fixes, without TI65132B, SPI touch,
    # or the newer phones' board-specific bias/PA initialisation.
    for relative in ('common/display-pipeline.py', 'common/display-dsi-fifo.py',
                     'common/display-bindings.py', 'common/display-resume-planes.py',
                     'common/dwc3-host-policy.py', 'common/dwc3-host-sink.py'):
        runpy.run_path(str(HERE.parent/relative))['apply'](kernel)
    fix_panel_probe(kernel)


if __name__=='__main__':
    import sys
    apply(sys.argv[1])
