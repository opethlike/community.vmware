# SPDX-License-Identifier: GPL-3.0-or-later

from unittest.mock import Mock, patch

import pytest
from pyVmomi import vim

from ansible_collections.community.vmware.plugins.modules import vmware_guest_controller as controller
from ...utils import AnsibleFailJson, fail_json


def present(kind, number=None):
    return dict(type=kind, state='present', controller_number=number, bus_sharing='noSharing')


def manager_with_devices(devices, requests):
    module = Mock()
    module.fail_json.side_effect = fail_json
    with patch.object(controller.PyVmomi, '__init__', lambda obj, mod: setattr(obj, 'module', mod)):
        manager = controller.PyVmomiHelper(module)
    manager.params = dict(sleep_time=0, gather_disk_controller_facts=False, controllers=requests)
    manager.current_vm_obj = Mock()
    for device in devices:
        device.deviceInfo = vim.Description()
    manager.current_vm_obj.config.hardware.device = devices
    manager.current_vm_obj.config.version = 'vmx-17'
    return manager


@pytest.mark.parametrize('kind,device_type', [
    ('paravirtual', vim.vm.device.ParaVirtualSCSIController),
    ('sata', vim.vm.device.VirtualAHCIController),
    ('nvme', vim.vm.device.VirtualNVMEController),
])
def test_present_disk_controller(kind, device_type):
    manager = manager_with_devices([], [present(kind, 2)])
    with patch.object(controller, 'wait_for_task'):
        assert manager.configure_disk_controllers()['changed']
    spec = manager.current_vm_obj.ReconfigVM_Task.call_args.kwargs['spec']
    assert len(spec.deviceChange) == 1
    device = spec.deviceChange[0].device
    assert isinstance(device, device_type)
    assert device.busNumber == 2

    manager = manager_with_devices([device], [present(kind, 2)])
    with patch.object(controller, 'wait_for_task'):
        assert not manager.configure_disk_controllers()['changed']
    manager.current_vm_obj.ReconfigVM_Task.assert_not_called()


def test_named_and_unnumbered_controllers_in_one_request():
    requests = [present('lsilogic'), present('paravirtual', 0), present('paravirtual', 0), present('sata', 0)]
    manager = manager_with_devices([], requests)
    with patch.object(controller, 'wait_for_task'):
        assert manager.configure_disk_controllers()['changed']
    changes = manager.config_spec.deviceChange
    assert [(type(s.device), s.device.busNumber) for s in changes] == [
        (vim.vm.device.VirtualLsiLogicController, 1),
        (vim.vm.device.ParaVirtualSCSIController, 0),
        (vim.vm.device.VirtualAHCIController, 0),
    ]


def test_conflicting_scsi_type_at_requested_bus():
    manager = manager_with_devices([vim.vm.device.VirtualLsiLogicController(busNumber=0)], [present('paravirtual', 0)])
    with pytest.raises(AnsibleFailJson), patch.object(controller, 'wait_for_task'):
        manager.configure_disk_controllers()
    manager.current_vm_obj.ReconfigVM_Task.assert_not_called()
