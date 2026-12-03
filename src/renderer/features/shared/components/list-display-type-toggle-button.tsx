import { DisplayTypeToggleButton } from '/@/renderer/features/shared/components/display-type-toggle-button';
import { useSettingsStore, useSettingsStoreActions } from '/@/renderer/store';
import { ItemListKey, ListDisplayType } from '/@/shared/types/types';

interface ListDisplayTypeToggleButtonProps {
    enableDetail?: boolean;
    listKey: ItemListKey;
    disabled?: boolean;
}

export const ListDisplayTypeToggleButton = ({
    enableDetail = false,
    listKey,
    disabled = false,
}: ListDisplayTypeToggleButtonProps) => {
    const displayType = useSettingsStore(
        (state) => state.lists[listKey]?.display,
    ) as ListDisplayType;
    const { setList } = useSettingsStoreActions();

    const handleToggleDisplayType = () => {
        let newDisplayType: ListDisplayType;

        if (enableDetail) {
            if (displayType === ListDisplayType.DETAIL) {
                newDisplayType = ListDisplayType.TABLE;
            } else if (displayType === ListDisplayType.TABLE) {
                newDisplayType = ListDisplayType.GRID;
            } else if (displayType === ListDisplayType.GRID) {
                newDisplayType = ListDisplayType.DETAIL;
            } else {
                newDisplayType = ListDisplayType.GRID;
            }
        } else {
            if (displayType === ListDisplayType.GRID) {
                newDisplayType = ListDisplayType.TABLE;
            } else if (displayType === ListDisplayType.TABLE) {
                newDisplayType = ListDisplayType.GRID;
            } else {
                newDisplayType = ListDisplayType.GRID;
            }
        }

        setList(listKey, {
            display: newDisplayType,
        });

        return;
    };

    return (
        <DisplayTypeToggleButton
            buttonProps={{ disabled }}
            displayType={displayType}
            onToggle={handleToggleDisplayType}
        />
    );
};
